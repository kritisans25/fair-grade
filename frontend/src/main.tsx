import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor/editor/editor.api'
import 'monaco-editor/features/register.all'
import 'monaco-editor/languages/definitions/python/register'
import 'monaco-editor/languages/definitions/cpp/register'
import 'monaco-editor/languages/definitions/java/register'
import editorWorker from 'monaco-editor/editor/editor.worker?worker'
import '@fontsource/atkinson-hyperlegible/400.css'
import '@fontsource/atkinson-hyperlegible/700.css'
import '@fontsource/caveat/600.css'
import '@fontsource/jetbrains-mono/400.css'
import './index.css'
import App from './App'

// Bundle Monaco locally so the editor works offline and without a CDN.
self.MonacoEnvironment = { getWorker: () => new editorWorker() }
loader.config({ monaco })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
