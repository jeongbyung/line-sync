<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { errorText } from '../api'
import { useAuthStore } from '../stores/auth'

const auth = useAuthStore()
const router = useRouter()
const form = ref({ username: '', display_name: '', password: '', role: '' })
const error = ref('')

async function submit() {
  error.value = ''
  try {
    await auth.signup(form.value)
    router.push('/')
  } catch (e) {
    error.value = errorText(e)
  }
}
</script>

<template>
  <div class="auth-wrap">
    <form class="panel auth" @submit.prevent="submit">
      <h1>회원가입</h1>
      <label>아이디</label>
      <input class="form-control" v-model="form.username" />
      <label>이름 (화면 표시)</label>
      <input class="form-control" v-model="form.display_name" placeholder="예: 김정훈" />
      <label for="role">역할</label>
      <select id="role" class="form-select" v-model="form.role" required>
        <option value="" disabled>역할을 선택하세요</option>
        <option value="production">생산 관리자 (투입 계획·공급·배차)</option>
        <option value="quality">품질 담당자 (재검토·조치 기록)</option>
      </select>
      <label>비밀번호 (6자 이상)</label>
      <input class="form-control" v-model="form.password" type="password" />
      <p v-if="error" class="error">{{ error }}</p>
      <button class="btn btn-primary w-100 mt-3" type="submit">가입하기</button>
      <p class="sub center"><RouterLink to="/login">로그인으로 돌아가기</RouterLink></p>
    </form>
  </div>
</template>

<style scoped>
.auth-wrap { min-height: 100vh; display: grid; place-items: center; background: var(--navy); }
.auth { width: 360px; padding: 28px; }
.full { width: 100%; justify-content: center; margin-top: 18px; }
.center { text-align: center; margin-top: 14px; }
</style>
