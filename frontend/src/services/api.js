import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: 15000,
  withCredentials: true,
})

api.interceptors.response.use((response) => response, (error) => {
  if (error.response?.status === 401 && !error.config?.url?.startsWith('/auth/')) {
    window.dispatchEvent(new Event('insightforge:session-expired'))
  }
  return Promise.reject(error)
})

const data = async (request) => (await request).data
const dataset = (id) => `/datasets/${encodeURIComponent(id)}`

export const getHealth = (signal) => data(api.get('/health', { signal }))
export const getAccount = (signal) => data(api.get('/auth/me', { signal })).catch((error) => {
  if (error.response?.status === 401) return null
  throw error
})
export const login = (credentials) => data(api.post('/auth/login', credentials))
export const register = (credentials) => data(api.post('/auth/register', credentials))
export const logout = () => data(api.post('/auth/logout')).catch((error) => {
  if (error.response?.status !== 401) throw error
})
export const getProvider = (signal) => data(api.get('/llm/health', { signal }))
export const getDatasets = (signal) => data(api.get('/datasets', { signal }))
export const getDataset = (id, signal) => data(api.get(dataset(id), { signal }))
export const getProfile = (id, signal) => data(api.get(`${dataset(id)}/profile`, { signal })).then((result) => result.profile)
export const getPreview = (id, offset, limit, signal, search = '') => data(api.get(`${dataset(id)}/preview`, { params: { offset, limit, search }, signal }))
export const getSemantics = (id, signal) => data(api.get(`${dataset(id)}/semantic-profile`, { signal, timeout: 60000 }))
export const refreshSemantics = (id) => data(api.post(`${dataset(id)}/semantic-profile/refresh`, undefined, { timeout: 60000 }))
export const getQuestions = (id, signal) => data(api.get(`${dataset(id)}/suggested-questions`, { signal, timeout: 60000 }))
export const getUploadPolicy = (signal) => data(api.get('/datasets/upload-policy', { signal }))
export const deleteDataset = (id) => data(api.delete(dataset(id)))
export const getCleaning = (id, signal) => data(api.get(`${dataset(id)}/cleaning/recommendations`, { signal, timeout: 60000 }))
export const getCleaningHistory = (id, signal) => data(api.get(`${dataset(id)}/cleaning/history`, { signal }))
export const previewCleaning = (id, plan) => data(api.post(`${dataset(id)}/cleaning/preview`, plan, { timeout: 90000 }))
export const applyCleaning = (id, plan) => data(api.post(`${dataset(id)}/cleaning/apply`, plan, { timeout: 90000 }))
export const startAnalysis = (id, body, signal) => data(api.post(`${dataset(id)}/analytics`, body, { signal }))
export const getAnalysis = (id, execution, signal) => data(api.get(`${dataset(id)}/analytics/${execution}`, { signal }))
export const resumeAnalysis = (id, execution, signal) => data(api.post(`${dataset(id)}/analytics/${execution}/resume`, undefined, { signal }))
export const getTrace = (id, execution, signal) => data(api.get(`${dataset(id)}/workflows/${execution}/activity`, { signal }))
export const getHistory = (params, signal) => data(api.get('/analytics/history', { params, signal }))

export function uploadDataset(file, onProgress, signal) {
  const form = new FormData()
  form.append('file', file)
  return data(api.post('/datasets/upload', form, { signal, onUploadProgress: onProgress, timeout: 180000 }))
}

export function errorMessage(error) {
  if (typeof error === 'string') return error
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join(' ')
  if (detail?.message) return detail.message
  if (error?.code === 'ECONNABORTED') return 'The request timed out. Try again or check the last saved result before repeating it.'
  if (error?.code === 'ERR_NETWORK') return 'Could not connect to the API. Check that the backend is running.'
  return error?.message || 'Something went wrong. Please try again.'
}

export const isCancelled = (error) => axios.isCancel(error) || error?.name === 'AbortError'

export default api

export const gallery = (id, signal) => data(api.get(dataset(id) + '/visualizations', { signal, timeout: 90000 }))
export const renderView = (id, version, plan, signal) => data(api.post(dataset(id) + '/visualizations/' + version + '/render', plan, { signal, timeout: 120000 }))
export const saveView = (id, version, bookmark) => data(api.post(dataset(id) + '/visualizations/' + version + '/save', bookmark))
export const savedViews = (id, signal) => data(api.get(dataset(id) + '/visualizations/saved', { signal }))
export const openView = (id, key, signal) => data(api.get(dataset(id) + '/visualizations/saved/' + key, { signal }))
