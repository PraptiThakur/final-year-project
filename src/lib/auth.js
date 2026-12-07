const API = '/api/auth'

async function request(path, options = {}) {
  let response

  try {
    response = await fetch(`${API}${path}`, {
      ...options,
      credentials: 'same-origin',
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
      },
    })
  } catch {
    throw new Error('Cannot connect to the MarineGuard authentication server')
  }

  const data = await response.json().catch(() => ({}))

  if (!response.ok) {
    const message =
      typeof data.detail === 'string'
        ? data.detail
        : response.status === 401
          ? 'Invalid credentials or expired session'
          : `Authentication failed (HTTP ${response.status})`

    throw new Error(message)
  }

  return data
}

export async function login(email, password) {
  const normalizedEmail = String(email || '').trim().toLowerCase()

  if (!normalizedEmail || !password) {
    throw new Error('Enter your registered email and password')
  }

  // Verify credentials against the real FastAPI user database.
  return request('/login', {
    method: 'POST',
    body: JSON.stringify({
      email: normalizedEmail,
      password,
    }),
  })
}

export async function getCurrentUser() {
  // The HTTP-only session cookie is sent automatically.
  return request('/me')
}

export async function logout() {
  return request('/logout', {
    method: 'POST',
  })
}

export async function register() {
  throw new Error(
    'Officer registration requires authorization from a MarineGuard administrator'
  )
}
