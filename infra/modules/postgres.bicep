// P-7.2 — Azure Database for PostgreSQL (Flexible Server) module.
//
// Creates:
//   - PostgreSQL Flexible Server 16 (sku/storage parameterized; defaults are
//     the free-tier shape: Standard_B1ms / Burstable / Premium_LRS 32 GB —
//     Burstable requires Premium_LRS, and HA is not supported on Burstable so
//     no highAvailability block is set)
//   - The `ppls-care` database
//
// Least-privilege service roles (infra/db/004_roles.sql):
//   Bicep cannot execute SQL, so the three LOGIN roles are created at deploy
//   time by running infra/db/004_roles.sql against this server. The deploy
//   pipeline sources the three role passwords from Key Vault (P-7.5) and
//   passes them to psql as environment variables:
//     ADMISSIONS_SVC_PASSWORD=$(az keyvault secret show --name ppls-care-admissions-svc ...)
//     BILLING_SVC_PASSWORD=...
//     ENGAGEMENT_SVC_PASSWORD=...
//   The `serviceRoles` output documents the role -> schema mapping for that
//   step (each role is restricted to its own schema; see 004_roles.sql).
//
// Private endpoint: optional per spec — not implemented. The server stays on
// its default endpoint; the P-7.1 NSG denies Internet inbound to the app
// subnet, and firewall rules can be added as needed.
//
// Build: az bicep build --file infra/modules/postgres.bicep

@description('Deployment name prefix (server name becomes <prefix>-pg).')
param deploymentName string = 'ppls-care'

@description('Azure region for the server and database.')
param location string = resourceGroup().location

@description('PostgreSQL administrator login.')
param adminLogin string

@description('PostgreSQL administrator password (Key Vault secret at deploy time).')
@secure()
param adminPassword string

@description('PostgreSQL major version.')
param postgresVersion string = '16'

@description('Server SKU name. Free-tier default: Standard_B1ms (1 vCore, 2 GiB) — confirmed valid Burstable SKU for eastasia.')
param skuName string = 'Standard_B1ms'

@description('Server SKU tier. Free-tier default: Burstable (cheapest tier; requires Premium_LRS storage and does not support HA or storage autoscale).')
param skuTier string = 'Burstable'

@description('Storage size in GB.')
param storageSizeGB int = 32

@description('Storage type.')
param storageType string = 'Premium_LRS'

@description('Public network access for the server.')
param publicNetworkAccess string = 'Enabled'

@description('Name of the database to create on the server.')
param databaseName string = 'ppls-care'

resource server 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: '${deploymentName}-pg'
  location: location
  sku: {
    name: skuName
    tier: skuTier
  }
  properties: {
    administratorLogin: adminLogin
    administratorLoginPassword: adminPassword
    version: postgresVersion
    network: {
      publicNetworkAccess: publicNetworkAccess
    }
    storage: {
      storageSizeGB: storageSizeGB
      type: storageType
    }
  }
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  name: databaseName
  parent: server
}

output serverId string = server.id
output serverName string = server.name
output serverFqdn string = server.properties.fullyQualifiedDomainName
output databaseName string = database.name
output postgresVersion string = server.properties.version

// Deploy-time contract for infra/db/004_roles.sql: each LOGIN role is
// restricted to its own schema (see 004_roles.sql for grants).
output serviceRoles array = [
  {
    name: 'admissions_svc_role'
    schema: 'admissions'
  }
  {
    name: 'billing_svc_role'
    schema: 'billing'
  }
  {
    name: 'engagement_svc_role'
    schema: 'engagement'
  }
]
