import axios from 'axios'

// API 주소는 Vite 환경 변수로 바꿀 수 있다 (frontend/.env 의 VITE_API_BASE_URL). 비밀 키는 넣지 않는다.
const api = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL || '/api' })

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
