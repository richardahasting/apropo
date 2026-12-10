/** Thin wrapper over fetch for the REST API. */
export class ApiClient {
  constructor(private base: string) {}

  /** GET a JSON resource. */
  async get<T>(path: string): Promise<T> {
    return (await fetch(this.base + path)).json();
  }

  post(path: string, body: unknown) {
    return fetch(this.base + path, { method: "POST", body: JSON.stringify(body) });
  }

  private sign(): string {
    return "";
  }

  #hidden(): void {}
}
