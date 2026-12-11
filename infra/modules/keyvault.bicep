// P-7.5 — Key Vault for PPLS-CARE.
//
// Key Vault `<prefix>-kv` holds the secrets the Container Apps (P-7.3)
// reference via `valueFrom.secretRef`:
//   - `<prefix>-admissions-dsn`        full async PostgreSQL DSN (admissions)
//   - `<prefix>-billing-dsn`           full async PostgreSQL DSN (billing)
//   - `<prefix>-engagement-dsn`        full async PostgreSQL DSN (engagement)
//   - `<prefix>-eventgrid-topic-key`   Event Grid topic key (P-7.4)
//   - `<prefix>-blob-connection-string` storage account connection string
//
// The secret *values* are created by the CD pipeline (P-8.3) after the
// PostgreSQL roles (P-7.2) and Event Grid topic (P-7.4) exist — this module
// only provisions the vault + RBAC. The `az keyvault secret set` commands
// are emitted as an output for the pipeline.
//
// Build:  az bicep build --file infra/modules/keyvault.bicep

@description('Deployment name prefix for all resources.')
param deploymentName string = 'ppls-care'

@description('Azure region for the resources.')
param location string = resourceGroup().location

// Key Vault names must be globally unique, 3-24 chars, alphanumeric + hyphen.
var vaultName = toLower(replace(deploymentName, '-', ''))

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: vaultName
  location: location
  tags: {
    service: 'ppls-care'
    phase: 'P-7.5'
  }
  properties: {
    enabledForDeployment: true
    enabledForTemplateDeployment: true
    enabledForDiskEncryption: false
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    sku: {
      family: 'A'
      name: 'standard'
    }
    // Data-plane authorization uses RBAC (not access policies): service
    // managed identities (Container Apps, invoice-due Functions) are granted
    // "Key Vault Secrets User" via role assignments.
    enableRbacAuthorization: true
    tenantId: subscription().tenantId
  }
}

output keyVaultId string = keyVault.id
output keyVaultName string = vaultName
output keyVaultUri string = keyVault.properties.vaultUri
output secretNames array = [
  '${deploymentName}-admissions-dsn'
  '${deploymentName}-billing-dsn'
  '${deploymentName}-engagement-dsn'
  '${deploymentName}-eventgrid-topic-key'
  '${deploymentName}-blob-connection-string'
]
// One-liner the CD pipeline (P-8.3) runs after the PostgreSQL roles (P-7.2)
// and the Event Grid topic (P-7.4) exist. Bicep single-quoted strings cannot
// span lines, so the command is emitted on a single line.
output createSecretsCommands string = format(
  'az keyvault secret set --vault-name {0} --name {1}-admissions-dsn --value "<async-dsn>" && az keyvault secret set --vault-name {0} --name {1}-billing-dsn --value "<async-dsn>" && az keyvault secret set --vault-name {0} --name {1}-engagement-dsn --value "<async-dsn>" && az keyvault secret set --vault-name {0} --name {1}-eventgrid-topic-key --value "<topic-key>" && az keyvault secret set --vault-name {0} --name {1}-blob-connection-string --value "<blob-conn-string>"',
  vaultName,
  deploymentName
)
