/** API roles, matching `Role` in kinship/api/security.py. */
export const API_ROLES = ["caregiver", "chw", "chw_supervisor", "clinician", "admin"] as const;
export type ApiRole = (typeof API_ROLES)[number];

/** Roles for a GitHub user id, from the server allow-lists. Everyone is a caregiver. */
export function rolesFor(
  githubId: string,
  lists: { admins: ReadonlySet<string>; chws: ReadonlySet<string> },
): ApiRole[] {
  const roles: ApiRole[] = ["caregiver"];
  if (lists.chws.has(githubId)) roles.push("chw");
  if (lists.admins.has(githubId)) roles.push("admin");
  return roles;
}
