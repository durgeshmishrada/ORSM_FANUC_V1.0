import axios from 'axios';

const api = axios.create({
  baseURL: '/api',
  timeout: 10000,
});

api.interceptors.request.use(
  (config) => {
    let token: string | null = null;
    try { token = localStorage.getItem('access_token'); } catch { /* storage blocked */ }
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// An expired or revoked session on a page → back to the landing page with the sign-in dialog.
// Not for the sign-in calls themselves: a wrong password must show its message, not reload the page.
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const url: string = error.config?.url ?? '';
    const authCall = url.startsWith('/auth/token') || url.startsWith('/auth/me');
    if (error.response?.status === 401 && !authCall) {
      try { localStorage.removeItem('access_token'); } catch { /* ignore */ }
      if (window.location.pathname !== '/') {
        window.location.href = `/?signin=${encodeURIComponent(window.location.pathname)}`;
      }
    }
    return Promise.reject(error);
  }
);

export default api;
