const AI_API_URL =
  import.meta.env.VITE_AI_API_URL || 'http://127.0.0.1:8001'

export async function checkAIHealth() {
  const response = await fetch(`${AI_API_URL}/api/ai/health`)

  if (!response.ok) {
    throw new Error('AI model health check failed')
  }

  return response.json()
}

export async function detectOilSpill(file) {
  if (!file) {
    throw new Error('Please select an image')
  }

  if (!['image/png', 'image/jpeg'].includes(file.type)) {
    throw new Error('Only PNG and JPEG images are supported')
  }

  if (file.size > 20 * 1024 * 1024) {
    throw new Error('Image must be smaller than 20 MB')
  }

  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(`${AI_API_URL}/api/ai/detect`, {
    method: 'POST',
    body: formData,
  })

  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(error.detail || `Prediction failed (${response.status})`)
  }

  const maskBlob = await response.blob()

  if (!maskBlob.type.startsWith('image/png')) {
    throw new Error('Unexpected prediction response format')
  }

  return {
    maskBlob,
    model: response.headers.get('X-Model') || 'SmallUNet-v1',
  }
}
