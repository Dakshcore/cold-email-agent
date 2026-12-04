import axios, { AxiosError } from 'axios';

export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const TOKEN_KEY = 'cea_access_token';

export const getToken = (): string | null => {
  if (typeof window === 'undefined') return null;
  try { return window.localStorage.getItem(TOKEN_KEY); } catch { return null; }
};
export const setToken = (token: string) => {
  try { window.localStorage.setItem(TOKEN_KEY, token); } catch { /* storage unavailable */ }
};
export const clearToken = () => {
  try { window.localStorage.removeItem(TOKEN_KEY); } catch { /* storage unavailable */ }
};

const api = axios.create({ baseURL: `${API_URL}/api` });

api.interceptors.request.use((config) => {
  const token = getToken();
  if (token) config.headers.set('Authorization', `Bearer ${token}`);
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (error: AxiosError) => {
    const url = error.config?.url || '';
    const isAuthCall = url.startsWith('/auth/login') || url.startsWith('/auth/register');
    if (error.response?.status === 401 && !isAuthCall && typeof window !== 'undefined') {
      clearToken();
      if (window.location.pathname !== '/login') window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

/** Turn any thrown error into a readable message, preferring the API `detail`. */
export const errorMessage = (err: unknown, fallback = 'Something went wrong'): string => {
  const e = err as AxiosError<any>;
  const detail = e?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((d: any) => d?.msg || JSON.stringify(d)).join('; ');
  }
  if (e?.response) return `${fallback} (HTTP ${e.response.status})`;
  if (e?.request) return `Cannot reach the server at ${API_URL}`;
  return e?.message || fallback;
};

export const login = async (email: string, password: string) => {
  const res = await api.post('/auth/login', { email, password });
  if (res.data?.access_token) setToken(res.data.access_token);
  return res.data;
};
export const register = async (data: { email: string; password: string; full_name: string; workspace_name: string }) => {
  const res = await api.post('/auth/register', data);
  if (res.data?.access_token) setToken(res.data.access_token);
  return res.data;
};
export const logout = () => {
  clearToken();
  if (typeof window !== 'undefined') window.location.href = '/login';
};
export const getMe = () => api.get('/auth/me');

export const uploadLeads = (file: File) => { const fd = new FormData(); fd.append('file', file); return api.post('/leads/upload-csv', fd); };
export const createCampaign = (data: any) => api.post('/campaigns/', data);
export const triggerCampaign = (id: string) => api.post(`/campaigns/${id}/send`);
export const getLeads = () => api.get('/leads/');
export const getCampaigns = () => api.get('/campaigns/');
export const getDashboard = () => api.get('/analytics/dashboard');
export const getFunnel = () => api.get('/analytics/funnel');
export const getPendingReviews = () => api.get('/review/pending');
export const startAbTest = (id: string, data: any) => api.post(`/campaigns/${id}/ab-test`, data);
export const getAbTest = (id: string) => api.get(`/campaigns/${id}/ab-test`);
export const getEvidence = (leadId: string) => api.get(`/leads/${leadId}/evidence`);
export const researchLead = (leadId: string) => api.post(`/leads/${leadId}/research`);
export const addEvidence = (leadId: string, data: { text: string; source_url: string }) => api.post(`/leads/${leadId}/evidence`, data);
export const approveReview = (id: string) => api.post(`/review/${id}/approve`);
export const rejectReview = (id: string, notes = '') => api.post(`/review/${id}/reject`, null, { params: notes ? { notes } : {} });

export const getMailboxHealth = () => api.get('/mailboxes/health');
export const addMailbox = (data: any) => api.post('/mailboxes/', data);
export const updateMailbox = (id: string, data: any) => api.patch(`/mailboxes/${id}`, data);
export const deleteMailbox = (id: string) => api.delete(`/mailboxes/${id}`);
export const testMailbox = (id: string) => api.post(`/mailboxes/${id}/test`);
export const getDomainProviders = () => api.get('/domains/providers');
export const getDomains = () => api.get('/domains/');
export const addDomain = (data: any) => api.post('/domains/', data);
export const updateDomain = (id: string, data: any) => api.patch(`/domains/${id}`, data);
export const checkDomain = (id: string) => api.post(`/domains/${id}/check`);
export const applyCloudflare = (id: string) => api.post(`/domains/${id}/cloudflare`);
export const deleteDomain = (id: string) => api.delete(`/domains/${id}`);
export const getDmarcSummary = () => api.get('/domains/dmarc/summary');
export const uploadDmarc = (file: File) => { const fd = new FormData(); fd.append('file', file); return api.post('/domains/dmarc/upload', fd); };

export default api;
