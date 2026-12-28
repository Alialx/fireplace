import { IntegrationGraph } from "@/components/integration-graph";

export default function DependencyExplorer() {
  return (
    <>
      <h1>Dependency Explorer</h1>
      <p>No repositories are connected yet.</p>
      <IntegrationGraph elements={[]} />
    </>
  );
}
