import axios from 'axios';
const api = axios.create({ baseURL: 'http://localhost:8000/api' });
export const uploadLeads = (file: File) => { const fd = new FormData(); fd.append('file', file); return api.post('/leads/upload-csv', fd); };
export const createCampaign = (data: any) => api.post('/campaigns/', data);
export const triggerCampaign = (id: string) => api.post(`/campaigns/${id}/send`);
export const getLeads = () => api.get('/leads/');
export const getCampaigns = () => api.get('/campaigns/');
