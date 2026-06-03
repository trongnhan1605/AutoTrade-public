/**
 * Toast Notification Utility
 * Provides a simple notification system to replace alert() calls
 * Can be enhanced with a toast library like react-toastify in the future
 */

const createToastElement = (message, type = 'info') => {
  const toast = document.createElement('div')
  toast.className = `toast toast-${type}`
  
  // Style the toast
  toast.style.cssText = `
    position: fixed;
    top: 20px;
    right: 20px;
    padding: 16px 20px;
    background: ${
      type === 'error' ? '#ef4444' :
      type === 'success' ? '#10b981' :
      type === 'warning' ? '#f59e0b' :
      '#3b82f6'
    };
    color: white;
    border-radius: 6px;
    box-shadow: 0 4px 6px rgba(0, 0, 0, 0.1);
    font-size: 14px;
    font-family: var(--font-family-base);
    max-width: 400px;
    word-wrap: break-word;
    animation: slideIn 0.3s ease-out;
    z-index: 9999;
  `
  
  // Add animation
  const style = document.createElement('style')
  if (!document.getElementById('toast-styles')) {
    style.id = 'toast-styles'
    style.textContent = `
      @keyframes slideIn {
        from {
          transform: translateX(400px);
          opacity: 0;
        }
        to {
          transform: translateX(0);
          opacity: 1;
        }
      }
      @keyframes slideOut {
        from {
          transform: translateX(0);
          opacity: 1;
        }
        to {
          transform: translateX(400px);
          opacity: 0;
        }
      }
    `
    document.head.appendChild(style)
  }
  
  toast.textContent = message
  document.body.appendChild(toast)
  
  // Auto remove after 4 seconds
  setTimeout(() => {
    toast.style.animation = 'slideOut 0.3s ease-out'
    setTimeout(() => {
      toast.remove()
    }, 300)
  }, 4000)
  
  return toast
}

export const toast = {
  success: (message) => {
    console.log('✅', message)
    createToastElement(message, 'success')
  },
  error: (message) => {
    console.error('❌', message)
    createToastElement(message, 'error')
  },
  warning: (message) => {
    console.warn('⚠️', message)
    createToastElement(message, 'warning')
  },
  info: (message) => {
    console.info('ℹ️', message)
    createToastElement(message, 'info')
  }
}

export default toast
