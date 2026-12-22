import { createContext } from "react";

import type { PermissionCode } from "@/types/auth";

export interface AuthorizationContextValue {
  permissions: readonly PermissionCode[];
  isAuthorizationReady: boolean;
  can: (permission: PermissionCode) => boolean;
  canAny: (permissions: readonly PermissionCode[]) => boolean;
  canAll: (permissions: readonly PermissionCode[]) => boolean;
  cannot: (permission: PermissionCode) => boolean;
}

export const AuthorizationContext =
  createContext<AuthorizationContextValue | null>(null);
