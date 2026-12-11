// Fleet-wide "needs attention" list for the top bar's status pill and bell.
// Polled while the app shell is on screen; the Dashboard reads its own copy.
import { reactive } from 'vue'
import api from './api'

export const fleet = reactive({ attention: [], loaded: false })
let timer = null

export async function refreshFleet() {
  try { fleet.attention = (await api.get('/metrics/attention')).data } catch { fleet.attention = [] }
  fleet.loaded = true
}
export function startFleetPolling() {
  if (timer) return
  refreshFleet()
  timer = setInterval(refreshFleet, 60000)
}
export function stopFleetPolling() {
  if (timer) clearInterval(timer)
  timer = null
}
