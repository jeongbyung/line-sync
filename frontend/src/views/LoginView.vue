<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { errorText } from '../api'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')

async function submit() {
  error.value = ''
  try {
    await auth.login(username.value, password.value)
    router.push('/')
  } catch (e) {
    error.value = errorText(e)
  }
}
</script>

<template>
  <div class="auth-wrap">
    <form class="panel auth" @submit.prevent="submit">
      <h1>CellSync</h1>
      <p class="sub">AMR 연계 의장 셀 교대 관제</p>
      <label>아이디</label>
      <input class="form-control" v-model="username" autocomplete="username" />
      <label>비밀번호</label>
      <input class="form-control" v-model="password" type="password" autocomplete="current-password" />
      <p v-if="error" class="error">{{ error }}</p>
      <button class="btn btn-primary w-100 mt-3" type="submit">로그인</button>
      <p class="sub center">계정이 없나요? <RouterLink to="/signup">회원가입</RouterLink></p>
    </form>
  </div>
</template>

<style scoped>
.auth-wrap { min-height: 100vh; display: grid; place-items: center; background: var(--navy); }
.auth { width: 360px; padding: 28px; }
.full { width: 100%; justify-content: center; margin-top: 18px; }
.center { text-align: center; margin-top: 14px; }
</style>
