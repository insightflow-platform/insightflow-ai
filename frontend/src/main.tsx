import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { ToastProvider } from './components/ui/toast'
import { AuthProvider, I18nProvider, ThemeProvider } from "./context"
import './index.css'

document.documentElement.dataset.density = localStorage.getItem('insightflow.density') || 'comfortable'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
    <I18nProvider>
      <AuthProvider>
        <ToastProvider>
          <App />
        </ToastProvider>
      </AuthProvider>
    </I18nProvider>
    </ThemeProvider>
  </StrictMode>,
)
