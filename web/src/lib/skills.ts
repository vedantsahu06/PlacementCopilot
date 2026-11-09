const SPECIAL_LABELS: Record<string, string> = {
  aws: "AWS",
  bigquery: "BigQuery",
  ci_cd: "CI/CD",
  cs: "CS",
  css: "CSS",
  dbms: "DBMS",
  etl: "ETL",
  fastapi: "FastAPI",
  gcp: "GCP",
  graphql: "GraphQL",
  grpc: "gRPC",
  html: "HTML",
  ios: "iOS",
  javascript: "JavaScript",
  langgraph: "LangGraph",
  langchain: "LangChain",
  mongodb: "MongoDB",
  mysql: "MySQL",
  nodejs: "Node.js",
  nosql: "NoSQL",
  oop: "OOP",
  opencv: "OpenCV",
  postgresql: "PostgreSQL",
  pytorch: "PyTorch",
  rest: "REST",
  sql: "SQL",
  typescript: "TypeScript",
};

export function skillLabel(id: string): string {
  const known = SPECIAL_LABELS[id];
  if (known) {
    return known;
  }
  return id
    .split(/[_-]/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
