/**
 * A path on this site to go back to, or null.
 *
 * @param {unknown} path
 * @returns {string|null}
 */
export function safeReturnPath(path) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) return null
  // eslint-disable-next-line no-control-regex
  if (/[\\\u0000-\u001f\u007f]/.test(path)) return null
  return path.slice(0, 2000)
}
