import { MfaRequired, type MfaChallenge } from "../mfaTypes";
import { api } from "../../../services/api";
import type { AuthenticatedUser, OrganizationOption, Role } from "../types";

interface OrganizationsDto {
  active_organization_id: string;
  organizations: { id: string; display_name: string; role: Role }[];
}

export interface OrganizationContext {
  activeOrganizationId: string;
  organizations: OrganizationOption[];
}

function mapOrganizations(dto: OrganizationsDto): OrganizationContext {
  return {
    activeOrganizationId: dto.active_organization_id,
    organizations: dto.organizations.map(({ id, display_name, role }) => ({
      id, displayName: display_name, role,
    })),
  };
}

export async function getOrganizations(): Promise<OrganizationContext> {
  const { data } = await api.get<OrganizationsDto>("/auth/organizations");
  return mapOrganizations(data);
}

export async function switchOrganization(organizationId: string): Promise<OrganizationContext> {
  const { data } = await api.post<OrganizationsDto>("/auth/organizations/switch", {
    organization_id: organizationId,
  });
  return mapOrganizations(data);
}

export interface UserDto {
  id: string;
  name: string;
  email: string;
  role: Role;
  active: boolean;
  created_at: string;
  permissions?: string[];
  custom_profile_id?: string | null;
  custom_profile_name?: string | null;
}

export function mapUserFromDto(dto: UserDto): AuthenticatedUser {
  return {
    id: dto.id,
    name: dto.name,
    email: dto.email,
    role: dto.role,
    active: dto.active,
    createdAt: dto.created_at,
    ...(dto.permissions !== undefined ? { permissions: dto.permissions } : {}),
    ...(dto.custom_profile_id !== undefined ? { customProfileId: dto.custom_profile_id } : {}),
    ...(dto.custom_profile_name !== undefined ? { customProfileName: dto.custom_profile_name } : {}),
  };
}

export async function login(email: string, password: string): Promise<AuthenticatedUser> {
  const { data } = await api.post<UserDto | MfaChallenge>("/auth/login", { email, password });

  if ("challenge_token" in data) throw new MfaRequired(data);
  return mapUserFromDto(data);
}

export async function getCurrentUser(): Promise<AuthenticatedUser> {
  const { data } = await api.get<UserDto>("/auth/me");

  return mapUserFromDto(data);
}

export async function logout(): Promise<void> {
  await api.post("/auth/logout");
}
