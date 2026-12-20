import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import api from '../api'

export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('cellsync_token') || '')
  const user = ref(JSON.parse(localStorage.getItem('cellsync_user') || 'null'))
  const isLoggedIn = computed(() => !!token.value)

  function save(data) {
    token.value = data.token
    user.value = data.user
    localStorage.setItem('cellsync_token', data.token)
    localStorage.setItem('cellsync_user', JSON.stringify(data.user))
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
    localStorage.removeItem('cellsync_token')
    localStorage.removeItem('cellsync_user')
  }

  return { token, user, isLoggedIn, login, signup, logout }
})
