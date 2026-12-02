/**
 * Roles mirror `shared/ppls_core/rbac.py::Role` — the JWT `roles` claim
 * values the backend gates on.
 */
export const ROLES = [
  'principal',
  'admin_finance',
  'teacher',
  'enrolled_parent',
  'prospective_parent',
] as const;

export type Role = (typeof ROLES)[number];
