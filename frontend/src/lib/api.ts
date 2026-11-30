export interface Health {
  status: string;
  db: string;
  version: string;
  env: string;
}

export async function getHealth(): Promise<Health> {
  const resp = await fetch("/api/v1/health");
  if (!resp.ok) {
    throw new Error(`health request failed: ${resp.status}`);
  }
  return (await resp.json()) as Health;
}
