"""Convert URDF-ordered Collada link meshes into coloured STEP files (per link + assembled home pose).

Usage: python dae2step.py <mesh_dir> <out_dir> <robot_name>
The result is a faceted (triangle) surface model: exact to the source meshes, not parametric CAD.
"""
import os, sys, time
import xml.etree.ElementTree as ET
import numpy as np
from OCP.gp import gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopLoc import TopLoc_Location
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace, BRepBuilderAPI_Sewing
from OCP.BRep import BRep_Builder
from OCP.TopoDS import TopoDS_Compound
from OCP.TCollection import TCollection_ExtendedString, TCollection_HAsciiString
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ColorType
from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
from OCP.TDataStd import TDataStd_Name
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.STEPControl import STEPControl_AsIs
from OCP.Interface import Interface_Static
from OCP.IFSelect import IFSelect_RetDone

NS = {'c': 'http://www.collada.org/2005/11/COLLADASchema'}
LINKS = ['base', 'j1', 'j2', 'j3', 'j4', 'j5', 'j6']
# Home pose (all joints 0) link origins in metres, from m20_25_18d_urdf_macro.xacro.
HOME = {'base': (0, 0, 0), 'j1': (0, 0, .425), 'j2': (.075, 0, .425), 'j3': (.075, 0, 1.265),
        'j4': (.075, 0, 1.48), 'j5': (.965, 0, 1.48), 'j6': (.965, 0, 1.48)}


def read_dae(path):
    """Return [(rgb, triangles Nx3x3 in metres)] grouped by material, node transforms applied."""
    root = ET.parse(path).getroot()
    colors = {}
    effects = {}
    for eff in root.iterfind('.//c:library_effects/c:effect', NS):
        c = eff.find('.//c:diffuse/c:color', NS)
        effects[eff.get('id')] = tuple(float(x) for x in c.text.split()[:3]) if c is not None else (0.8, 0.8, 0.8)
    for mat in root.iterfind('.//c:library_materials/c:material', NS):
        colors[mat.get('id')] = effects.get(mat.find('c:instance_effect', NS).get('url')[1:], (0.8, 0.8, 0.8))
    geoms = {g.get('id'): g for g in root.iterfind('.//c:library_geometries/c:geometry', NS)}
    out = []

    def tris_of(geom, M, bind):
        mesh = geom.find('c:mesh', NS)
        vin = mesh.find('c:vertices/c:input[@semantic="POSITION"]', NS)
        src = mesh.find('c:source[@id="%s"]' % vin.get('source')[1:], NS)
        pos = np.array(src.find('c:float_array', NS).text.split(), float).reshape(-1, 3)
        pos = (np.c_[pos, np.ones(len(pos))] @ M.T)[:, :3]
        vid = mesh.find('c:vertices', NS).get('id')
        for tri in mesh.findall('c:triangles', NS):
            inputs = tri.findall('c:input', NS)
            stride = max(int(i.get('offset')) for i in inputs) + 1
            voff = next(int(i.get('offset')) for i in inputs if i.get('source')[1:] == vid)
            idx = np.array(tri.find('c:p', NS).text.split(), int).reshape(-1, stride)[:, voff].reshape(-1, 3)
            out.append((colors.get(bind.get(tri.get('material'), ''), (0.8, 0.8, 0.8)), pos[idx]))

    def walk(node, M):
        m = node.find('c:matrix', NS)
        if m is not None:
            M = M @ np.array(m.text.split(), float).reshape(4, 4)
        for ig in node.findall('c:instance_geometry', NS):
            bind = {im.get('symbol'): im.get('target')[1:] for im in ig.iterfind('.//c:instance_material', NS)}
            tris_of(geoms[ig.get('url')[1:]], M, bind)
        for child in node.findall('c:node', NS):
            walk(child, M)

    for n in root.find('.//c:library_visual_scenes/c:visual_scene', NS).findall('c:node', NS):
        walk(n, np.eye(4))
    # merge groups of identical colour
    merged = {}
    for rgb, t in out:
        merged.setdefault(rgb, []).append(t)
    return [(rgb, np.vstack(ts)) for rgb, ts in merged.items()]


def shell_of(tris, scale=1000.0):
    """Sewn shell of planar triangle faces, in millimetres."""
    sew = BRepBuilderAPI_Sewing(1e-3)
    n = 0
    for a, b, c in tris * scale:
        if np.linalg.norm(np.cross(b - a, c - a)) < 1e-9:
            continue  # degenerate triangle
        poly = BRepBuilderAPI_MakePolygon(gp_Pnt(*a), gp_Pnt(*b), gp_Pnt(*c), True)
        f = BRepBuilderAPI_MakeFace(poly.Wire(), True)
        if f.IsDone():
            sew.Add(f.Face())
            n += 1
    sew.Perform()
    return sew.SewedShape(), n


def new_doc():
    doc = TDocStd_Document(TCollection_ExtendedString('MDTV-XCAF'))
    return doc, XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()), XCAFDoc_DocumentTool.ColorTool_s(doc.Main())


def add_link(shapes, ctool, name, groups):
    """Add one link as a coloured compound; returns its label."""
    comp = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(comp)
    parts = []
    total = 0
    for rgb, tris in groups:
        sh, n = shell_of(tris)
        total += n
        bb.Add(comp, sh)
        parts.append((sh, rgb))
    label = shapes.AddShape(comp, False)
    TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))
    for sh, rgb in parts:
        sub = shapes.AddSubShape(label, sh)
        if not sub.IsNull():
            ctool.SetColor(sub, Quantity_Color(*rgb, Quantity_TOC_RGB), XCAFDoc_ColorType.XCAFDoc_ColorSurf)
    return label, total


def write(doc, path):
    Interface_Static.SetCVal_s('write.step.schema', 'AP214IS')
    Interface_Static.SetCVal_s('xstep.cascade.unit', 'MM')
    Interface_Static.SetCVal_s('write.step.unit', 'MM')
    w = STEPCAFControl_Writer()
    w.SetColorMode(True)
    w.SetNameMode(True)
    w.Transfer(doc, STEPControl_AsIs)
    assert w.Write(path) == IFSelect_RetDone, path


def main():
    mesh_dir, out_dir, robot = sys.argv[1:4]
    os.makedirs(out_dir, exist_ok=True)
    asm_doc, asm_shapes, asm_colors = new_doc()
    top = asm_shapes.NewShape()
    TDataStd_Name.Set_s(top, TCollection_ExtendedString(robot))
    for link in LINKS:
        t0 = time.time()
        groups = read_dae(os.path.join(mesh_dir, link + '.dae'))
        # assembly component (one per link) at the home pose
        label, n = add_link(asm_shapes, asm_colors, f'{robot}_{link}', groups)
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(*[v * 1000.0 for v in HOME[link]]))
        asm_shapes.AddComponent(top, label, TopLoc_Location(tr))
        print(f'{link}: {n} faces, {len(groups)} colours, {time.time() - t0:.1f}s', flush=True)
    asm_shapes.UpdateAssemblies()
    write(asm_doc, os.path.join(out_dir, f'{robot}_assembly.step'))
    print('done', flush=True)


if __name__ == '__main__':
    main()
    os._exit(0)  # OCP can segfault during interpreter teardown
