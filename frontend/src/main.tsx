import axios from 'axios'
import { localizeErrorBody } from './i18n/progress'
import { getLanguage } from './i18n/runtime'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import 'antd/dist/reset.css'
import './index.css'
import App from './App.tsx'
import { ThemeProvider } from './theme/ThemeProvider'

// Direct Axios calls (including the template editor) use the same locale as the API client.
axios.defaults.headers.common['X-UI-Language'] = getLanguage()
axios.interceptors.response.use(undefined, error => {
  localizeErrorBody(error.response?.data)
  return Promise.reject(error)
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <App />
    </ThemeProvider>
  </StrictMode>,
)
