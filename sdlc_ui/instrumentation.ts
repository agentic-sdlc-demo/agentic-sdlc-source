// Runs once when a server instance starts (next dev, next start, the standalone image), before any request: the
// CopilotKit runtime reads its telemetry switch from the environment when it is first loaded, on the first request.
//
// CopilotKit's telemetry is off. This service talks to its own backends only (the browser to this origin only);
// usage reports to a third party are not one of them. The runtime tells the browser through its runtime info, so
// CopilotKit's browser code sends none either. Set here, not per environment, so no deployment can forget it.
export function register(): void {
  process.env.COPILOTKIT_TELEMETRY_DISABLED = "true";
}
