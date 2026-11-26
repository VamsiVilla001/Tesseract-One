import { createApp } from 'vue'
import App from './App.vue'
import './style.css'
import { applyTheme, initialTheme } from './theme'

applyTheme(initialTheme(), false)
createApp(App).mount('#app')
