// Copy text to the clipboard. navigator.clipboard only exists on https or
// localhost, and this app is often opened over plain http on a LAN address, so
// fall back to a hidden textarea and execCommand. Throws if both fail.
export async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text)
    return
  }
  const ta = document.createElement('textarea')
  ta.value = text
  ta.setAttribute('readonly', '')
  ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0'
  document.body.appendChild(ta)
  ta.select()
  ta.setSelectionRange(0, text.length)
  let ok = false
  try { ok = document.execCommand('copy') } finally { document.body.removeChild(ta) }
  if (!ok) throw new Error('copy not allowed')
}
