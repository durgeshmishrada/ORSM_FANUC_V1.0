"""FANUC M-20iD/25: geometry, limits and forward kinematics.

Source: FANUC's official URDF `m20_25_18d_urdf_macro.xacro` (fanuc_description, Apache-2.0), copied unmodified to
app/web/models/fanuc-m20id-25/. Speeds: FANUC M-20iD/25 data sheet / URDF velocity limits.

Joint values everywhere in this app are in CONTROLLER (teach-pendant) terms: FANUC measures J3 from the horizontal,
so the URDF joint is q3_urdf = J3 + J2 (J2/J3 interaction, factor 1, as in FANUC's ROS 2 driver).
"""
import math

import numpy as np

MODEL = 'FANUC M-20iD/25'
AXES = ('J1', 'J2', 'J3', 'J4', 'J5', 'J6')

# URDF joint origins (m) and axes, parent -> child, all rpy = 0.
ORIGINS = np.array([[0, 0, 0.425], [0.075, 0, 0], [0, 0, 0.840], [0, 0, 0.215], [0.890, 0, 0], [0, 0, 0]])
AXIS_VECTORS = np.array([[0, 0, 1], [0, 1, 0], [0, -1, 0], [-1, 0, 0], [0, -1, 0], [-1, 0, 0]], float)
FLANGE = np.array([0.090, 0, 0])
WORLD_Z = 0.425  # FANUC world frame origin above the base (URDF link "wbase")

# Controller-terms limits (deg). J1 and J6 use the data-sheet totals (340, 720); J2, J4, J5 the URDF.
# J3: the controller range is not published per direction; we apply the URDF range [-90, 220] both to J3 and to the
# drawn joint J3 + J2 (conservative, same as the earlier OMINISIGHT viewer). Display/simulation limits only.
LIMITS = np.array([[-170, 170], [-100, 160], [-90, 220], [-200, 200], [-180, 180], [-360, 360]], float)
DRAWN_J3_LIMITS = (-90.0, 220.0)
MAX_SPEED = np.array([210, 210, 265, 420, 420, 720], float)  # deg/s
PAYLOAD_KG = 25.0
REACH_MM = 1831.0


def to_urdf(q_ctrl_deg):
    """Controller-terms joints (deg) -> URDF joint angles (rad)."""
    q = np.radians(np.asarray(q_ctrl_deg, float))
    q = q.copy()
    q[2] = q[2] + q[1]
    return q


def _rot(axis, angle):
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    C = 1 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


# Fixed rotation flange -> FANUC flange frame: rpy (180, -90, 0) deg from the URDF.
def _rpy(r, p, y):
    return _rot((0, 0, 1), y) @ _rot((0, 1, 0), p) @ _rot((1, 0, 0), r)


FANUC_FLANGE_R = _rpy(math.pi, -math.pi / 2, 0)


def forward(q_ctrl_deg):
    """Flange pose for controller-terms joints.

    Returns (frames, xyzwpr): frames = list of 7 (R, p) link frames in the base frame (m), and the FANUC flange pose
    in the FANUC world frame as X Y Z (mm), W P R (deg), with R = Rz(r) Ry(p) Rx(w).
    """
    q = to_urdf(q_ctrl_deg)
    R = np.eye(3)
    p = np.zeros(3)
    frames = [(R, p)]
    for i in range(6):
        p = p + R @ ORIGINS[i]
        R = R @ _rot(AXIS_VECTORS[i], q[i])
        frames.append((R, p))
    p_flange = p + R @ FLANGE
    Rf = R @ FANUC_FLANGE_R
    x, y, z = (p_flange - np.array([0, 0, WORLD_Z])) * 1000.0
    return frames, [float(x), float(y), float(z), *wpr(Rf)]


def wpr(R):
    """FANUC W, P, R (deg) of a rotation matrix: R = Rz(r) Ry(p) Rx(w)."""
    p = math.atan2(-R[2, 0], math.hypot(R[0, 0], R[1, 0]))
    if abs(math.cos(p)) < 1e-9:  # gimbal: fix r = 0
        w = math.atan2(-R[1, 2], R[1, 1])
        r = 0.0
    else:
        w = math.atan2(R[2, 1], R[2, 2])
        r = math.atan2(R[1, 0], R[0, 0])
    return [math.degrees(w), math.degrees(p), math.degrees(r)]


def within_limits(q_ctrl_deg):
    q = np.asarray(q_ctrl_deg, float)
    if np.any(q < LIMITS[:, 0] - 1e-6) or np.any(q > LIMITS[:, 1] + 1e-6):
        return False
    drawn = q[2] + q[1]
    return DRAWN_J3_LIMITS[0] - 1e-6 <= drawn <= DRAWN_J3_LIMITS[1] + 1e-6
