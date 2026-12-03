// P-7.5 — Entra External ID app + role claims (RBAC).
//
// The 5 role claims (from ``shared/ppls_core/rbac.py`` ``Role`` enum, which
// mirrors Table 4 of the manuscript):
//   - principal            Principal/Administrator
//   - admin_finance        Administrative/Finance Officer
//   - teacher              Teacher / Teacher Aide
//   - enrolled_parent      Enrolled Parent/Guardian
//   - prospective_parent   Prospective Parent
//
// Entra External ID app *registrations* and their app roles cannot be created
// via Bicep (the Microsoft identity/... resource types are not deployable).
// This module:
//   1. Emits the `az` commands to create the app registration + the 5 app
//      roles + the API permission (the ``roles`` claim) for the pipeline.
//   2. Assigns the app (by client id, once it exists) to the Container Apps
//      services via RBAC role assignments, so the services can read the
//      secrets they need.
//
// Build:  az bicep build --file infra/modules/entra.bicep

@description('Deployment name prefix for all resources.')
param deploymentName string = 'ppls-care'

// No `location` param: the Entra app registration is tenant-scoped and the
// RBAC assignment is resource-group-scoped, so neither consumes a location.
@description('Entra tenant id (the directory the app registration lives in). Used by the emitted `az account set` command so the pipeline selects the right tenant.')
param entraTenantId string = ''

@description('Client (application) id of the Entra External ID app. Empty = skip RBAC assignments (app not created yet).')
param entraAppClientId string = ''

// The 5 role claims — must match the ``Role`` enum in shared/ppls_core/rbac.py.
var roleClaims = [
  'principal'
  'admin_finance'
  'teacher'
  'enrolled_parent'
  'prospective_parent'
]

// The 5 app roles (the `roles` claim) are defined in the app registration's
// manifest (appRoles) — set via the portal or `az ad app update --manifest`
// after the app is created. The command below creates the app registration,
// grants the user_impersonation API permission, and creates the service
// principal the RBAC assignment below targets.
// One-liner the CD pipeline (P-8.3) runs. Bicep single-quoted strings cannot
// span lines, so the command is emitted on a single line.
var appRegistrationCommands = format(
  'az account set --tenant {0} && az ad app create --display-name "PPLS-CARE External ID" && az ad app permission add --id <app-id> --api-id <api-id> --scope user_impersonation && az ad sp create --id <app-id> && az ad app list --query "[?displayName==`PPLS-CARE External ID`].appId" --output tsv',
  entraTenantId
)

// RBAC: grant the app (once created) Contributor on the resource group so it
// can read the secrets the services reference. Only deployed when the app
// client id is known. Uses the well-known built-in Contributor role GUID
// (Bicep cannot reference built-in role definitions via subscription()).
resource appRoleAssignment 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (entraAppClientId != '') {
  name: guid(deploymentName, 'entra-app-rbac')
  scope: resourceGroup()
  properties: {
    roleDefinitionId: 'b24988ac-6180-42a4-ab78-41f9822294f0' // Contributor
    principalId: entraAppClientId
    principalType: 'Application'
  }
}

output roleClaims array = roleClaims
output appRegistrationCommands string = appRegistrationCommands
output entraAppClientId string = entraAppClientId
