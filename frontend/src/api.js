import axios from 'axios'

const api = axios.create({ baseURL: '/api' })

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('cellsync_token')
  if (token) config.headers.Authorization = `Token ${token}`
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401 && !location.pathname.startsWith('/login')) {
      localStorage.removeItem('cellsync_token')
      location.href = '/login'
    }
    return Promise.reject(err)
  },
)

export const errorText = (e) => e.response?.data?.detail || '요청을 처리하지 못했습니다.'

export default api
