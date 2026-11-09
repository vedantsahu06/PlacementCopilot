export function scoreTone(score: number): "success" | "warning" | "danger" {
  if (score >= 75) {
    return "success";
  }
  if (score >= 50) {
    return "warning";
  }
  return "danger";
}
