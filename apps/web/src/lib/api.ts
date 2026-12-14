export const API_URL: string =
  import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export interface HealthResponse {
  status: 'ok' | 'error'
  db: string
}

/** GET /health on the API; throws when the API is not healthy. */
export async function fetchHealth(
  fetchImpl: typeof fetch = fetch,
): Promise<HealthResponse> {
  const response = await fetchImpl(`${API_URL}/health`)
  if (!response.ok) {
    throw new Error(`Health check failed (HTTP ${response.status})`)
  }
  return (await response.json()) as HealthResponse
}
