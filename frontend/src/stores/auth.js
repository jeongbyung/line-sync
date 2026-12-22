import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import api from '../api'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('linesync_token') || '')
  const user = ref(JSON.parse(localStorage.getItem('linesync_user') || 'null'))
  const isLoggedIn = computed(() => !!token.value)

  function save(data) {
    token.value = data.token
    user.value = data.user
    localStorage.setItem('linesync_token', data.token)
    localStorage.setItem('linesync_user', JSON.stringify(data.user))
  }

  // 역할(F01): 서버가 준 can 목록으로 버튼을 켜고 끈다. 실제 검사는 서버가 한다
  const can = (role) => !!user.value?.can?.includes(role)

  function setUser(data) {
    user.value = data
    localStorage.setItem('linesync_user', JSON.stringify(data))
  }

  async function refresh() {
    if (!token.value) return
    try { setUser((await api.get('/accounts/me/')).data) } catch { /* 만료된 토큰은 api.js가 로그인으로 보낸다 */ }
  }

  async function chooseRole(role) {
    setUser((await api.patch('/accounts/me/', { role })).data)
  }

  async function login(username, password) {
    const { data } = await api.post('/accounts/login/', { username, password })
    save(data)
  }

  async function signup(payload) {
    const { data } = await api.post('/accounts/signup/', payload)
    save(data)
  }

  async function logout() {
    try { await api.post('/accounts/logout/') } catch { /* 토큰이 이미 없으면 무시 */ }
    token.value = ''
    user.value = null
    localStorage.removeItem('linesync_token')
    localStorage.removeItem('linesync_user')
  }

  return { token, user, isLoggedIn, can, refresh, chooseRole, login, signup, logout }
})
