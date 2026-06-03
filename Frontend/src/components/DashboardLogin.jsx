import { useEffect, useState } from 'react'
import { toast } from '../utils/toastNotification'

export default function DashboardLogin({ apiUrl, currentUser, onLoginSuccess, onBack }) {
  const [form, setForm] = useState({ username: '', password: '' })
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (currentUser) {
      onLoginSuccess(currentUser)
    }
  }, [currentUser, onLoginSuccess])

  const submit = async (event) => {
    event.preventDefault()
    if (!form.username || !form.password) {
      toast.error('Nhap username va mat khau')
      return
    }

    setSubmitting(true)
    try {
      const res = await fetch(`${apiUrl}/api/auth/login`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      })
      const body = await res.json().catch(() => ({}))
      if (!res.ok || body?.status === 'error') {
        throw new Error(body?.error || `HTTP ${res.status}`)
      }
      onLoginSuccess(body?.data?.user || null)
      toast.success('Dang nhap thanh cong')
    } catch (error) {
      toast.error(`Dang nhap that bai: ${error.message}`)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="dashboard-route-shell">
      <div className="dashboard-login-card">
        <div className="dashboard-login-head">
          <span>Admin Dashboard</span>
          <h1>Dang nhap</h1>
        </div>

        <form className="dashboard-login-form" onSubmit={submit}>
          <label>
            <span>Username</span>
            <input
              type="text"
              value={form.username}
              onChange={(event) => setForm((prev) => ({ ...prev, username: event.target.value }))}
              placeholder="Tên đăng nhập"
            />
          </label>
          <label>
            <span>Password</span>
            <input
              type="password"
              value={form.password}
              onChange={(event) => setForm((prev) => ({ ...prev, password: event.target.value }))}
              placeholder="Mật khẩu"
            />
          </label>

          <div className="dashboard-login-actions">
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Dang nhap...' : 'Vao Dashboard'}
            </button>
            <button type="button" className="btn btn-secondary" onClick={onBack}>
              Ve trang chinh
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
