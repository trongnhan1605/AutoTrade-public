import { useEffect, useState } from 'react'
import './App.css'
import { toast } from './utils/toastNotification'
import MonitorStep from './views/MonitorStep'
import DashboardLogin from './components/DashboardLogin'
import HomeWorkspace from './pages/HomeWorkspace'

function getDefaultApiUrl() {
  const explicitApiUrl = import.meta.env.VITE_API_URL
  if (explicitApiUrl) {
    return explicitApiUrl
  }

  if (['5173', '5174'].includes(window.location.port)) {
    return `${window.location.protocol}//${window.location.hostname}:5000`
  }

  return window.location.origin
}

function App() {
  const [pathname, setPathname] = useState(() => window.location.pathname)
  const [currentUser, setCurrentUser] = useState(null)
  const [authReady, setAuthReady] = useState(() => !window.location.pathname.startsWith('/dashboard'))
  const API_URL = getDefaultApiUrl()

  const navigate = (nextPath, replace = false) => {
    if (replace) {
      window.history.replaceState({}, '', nextPath)
    } else {
      window.history.pushState({}, '', nextPath)
    }
    setPathname(nextPath)
    window.scrollTo({ top: 0, behavior: 'auto' })
  }

  useEffect(() => {
    const handlePopState = () => setPathname(window.location.pathname)
    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  useEffect(() => {
    const isDashboardRoute = pathname.startsWith('/dashboard')
    if (!isDashboardRoute) {
      return
    }

    let isCancelled = false
    queueMicrotask(() => {
      if (!isCancelled) {
        setAuthReady(false)
      }
    })

    fetch(`${API_URL}/api/auth/me`, {
      credentials: 'include',
    })
      .then(async (res) => {
        const body = await res.json().catch(() => ({}))
        if (!res.ok || body?.status === 'error') {
          throw new Error(body?.error || `HTTP ${res.status}`)
        }
        return body?.data?.user || null
      })
      .then((user) => {
        if (isCancelled) return
        setCurrentUser(user)
        setAuthReady(true)
        if (pathname === '/dashboard/login') {
          navigate('/dashboard', true)
        }
      })
      .catch(() => {
        if (isCancelled) return
        setCurrentUser(null)
        setAuthReady(true)
        if (pathname !== '/dashboard/login') {
          navigate('/dashboard/login', true)
        }
      })

    return () => {
      isCancelled = true
    }
  }, [API_URL, pathname])

  useEffect(() => {
    if (pathname.startsWith('/dashboard')) {
      return
    }

    let isCancelled = false
    fetch(`${API_URL}/api/auth/me`, {
      credentials: 'include',
    })
      .then(async (res) => {
        const body = await res.json().catch(() => ({}))
        if (!res.ok || body?.status === 'error') {
          throw new Error(body?.error || `HTTP ${res.status}`)
        }
        return body?.data?.user || null
      })
      .then((user) => {
        if (isCancelled) return
        setCurrentUser(user)
      })
      .catch(() => {
        if (isCancelled) return
        setCurrentUser(null)
      })

    return () => {
      isCancelled = true
    }
  }, [API_URL, pathname])

  const handleOpenDashboard = () => {
    navigate(currentUser ? '/dashboard' : '/dashboard/login')
  }

  const handleOpenDashboardProfile = () => {
    navigate('/dashboard?modal=profile')
  }

  const handleOpenDashboardPassword = () => {
    navigate('/dashboard?modal=password')
  }

  const handleBackHome = () => {
    navigate('/')
  }

  const handleLoginSuccess = (user) => {
    setCurrentUser(user)
    setAuthReady(true)
    navigate('/dashboard', true)
  }

  const handleUnauthorized = () => {
    setCurrentUser(null)
    setAuthReady(true)
    navigate('/dashboard/login', true)
    toast.warning('Phien dang nhap da het han')
  }

  const handleLogout = async () => {
    try {
      await fetch(`${API_URL}/api/auth/logout`, {
        method: 'POST',
        credentials: 'include',
      })
    } catch {
      // Ignore network/logout cleanup errors.
    }
    setCurrentUser(null)
    navigate('/dashboard/login', true)
  }

  const handleHomeLogout = async () => {
    try {
      await fetch(`${API_URL}/api/auth/logout`, {
        method: 'POST',
        credentials: 'include',
      })
    } catch {
      // Ignore network/logout cleanup errors.
    }
    setCurrentUser(null)
    navigate('/', true)
  }

  if (pathname === '/dashboard/login') {
    return (
      <DashboardLogin
        apiUrl={API_URL}
        currentUser={currentUser}
        onLoginSuccess={handleLoginSuccess}
        onBack={handleBackHome}
      />
    )
  }

  if (pathname.startsWith('/dashboard')) {
    if (!authReady) {
      return (
        <div className="dashboard-route-shell">
          <div className="dashboard-login-card dashboard-loading-card">
            <p>Dang tai dashboard...</p>
          </div>
        </div>
      )
    }

    if (!currentUser) {
      return (
        <DashboardLogin
          apiUrl={API_URL}
          currentUser={currentUser}
          onLoginSuccess={handleLoginSuccess}
          onBack={handleBackHome}
        />
      )
    }

    return (
      <div className="app-container app-container-dashboard">
        <MonitorStep
          apiUrl={API_URL}
          currentUser={currentUser}
          onLogout={handleLogout}
          onUnauthorized={handleUnauthorized}
          onBackHome={handleBackHome}
        />
      </div>
    )
  }

  return (
    <HomeWorkspace
      apiUrl={API_URL}
      onOpenDashboard={handleOpenDashboard}
      onOpenDashboardProfile={handleOpenDashboardProfile}
      onOpenDashboardPassword={handleOpenDashboardPassword}
      onLogout={handleHomeLogout}
      onUnauthorized={handleUnauthorized}
      currentUser={currentUser}
    />
  )
}

export default App
