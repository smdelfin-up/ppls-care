// P-7.4 — Event Grid topic + subscriptions.
//
// Creates:
//   - Event Grid topic `<prefix>-events` (the single topic all three services
//     publish to via EVENTGRID_TOPIC_ENDPOINT/KEY)
//   - Two HTTP webhook subscriptions that fan the topic out to the P-7.3
//     Container Apps (internal FQDNs `<app>.<env>.internal`):
//       `<prefix>-billing-sub`   admissions.student.enrolled -> POST /v1/billing/events
//       `<prefix>-engagement-sub` billing.payment.verified, billing.invoice.due
//                                 -> POST /v1/engagement/events
//
// Event names use the dot-notation the services actually publish/consume
// (spec said `StudentEnrolled`/`PaymentVerified`/`InvoiceDue`):
//   admissions.student.enrolled  (admissions-svc -> billing-svc ledger init)
//   billing.payment.verified     (billing-svc -> engagement-svc notification
//                                 + billing-svc receipt consumer)
//   billing.invoice.due          (billing-svc -> engagement-svc reminder)
//
// Auth: the topic's event key is stored in Key Vault as
// `<prefix>-eventgrid-topic-key` (P-7.5) and injected into the services as
// EVENTGRID_TOPIC_KEY (see containerapps.bicep secret refs). The webhook
// subscriptions here are inbound (topic -> services) and use Event Grid's
// own delivery; the services' consumer endpoints have no JWT gate (Event
// Grid event-key auth on the consumer side is a follow-up hardening step).
//
// Endpoints: the subscription endpoints default to the P-7.3 internal FQDNs
// derived from deploymentName; pass billingEndpoint/engagementEndpoint to
// override (e.g. once the apps move behind the P-7.6 API Management gateway
// or a VNet-integrated private link).
//
// Build: az bicep build --file infra/modules/eventgrid.bicep

@description('Deployment name prefix (topic becomes <prefix>-events).')
param deploymentName string = 'ppls-care'

@description('Azure region for the topic and subscriptions.')
param location string = resourceGroup().location

@description('Container Apps environment name (P-7.3) used to derive the default internal endpoints.')
param environmentName string = '${deploymentName}-cae'

@description('Billing-svc webhook endpoint. Empty = <prefix>-billing.<env>.internal (P-7.3 internal FQDN).')
param billingEndpoint string = ''

@description('Engagement-svc webhook endpoint. Empty = <prefix>-engagement.<env>.internal (P-7.3 internal FQDN).')
param engagementEndpoint string = ''

var topicName = '${deploymentName}-events'

var billingWebhook = billingEndpoint == '' ? 'https://${deploymentName}-billing.${environmentName}.internal' : billingEndpoint
var engagementWebhook = engagementEndpoint == '' ? 'https://${deploymentName}-engagement.${environmentName}.internal' : engagementEndpoint

resource topic 'Microsoft.EventGrid/topics@2025-02-15' = {
  name: topicName
  location: location
  properties: {
  }
}

// Event Grid event subscriptions are Microsoft.EventGrid/eventSubscriptions
// scoped to the source topic (NOT a topics/topics child type, which does not
// exist and fails with BadRequest). The webhook URL is set via
// properties.destination.properties.endpointUrl; endpointBaseUrl is a
// read-only field Azure computes from it (BCP073 if assigned directly).
resource billingSub 'Microsoft.EventGrid/eventSubscriptions@2025-02-15' = {
  name: '${deploymentName}-billing-sub'
  scope: topic
  properties: {
    destination: {
      endpointType: 'WebHook'
      properties: {
        endpointUrl: '${billingWebhook}/v1/billing/events'
      }
    }
    eventDeliverySchema: 'EventGridSchema'
    filter: {
      includedEventTypes: [
        'admissions.student.enrolled'
      ]
    }
  }
}

resource engagementSub 'Microsoft.EventGrid/eventSubscriptions@2025-02-15' = {
  name: '${deploymentName}-engagement-sub'
  scope: topic
  properties: {
    destination: {
      endpointType: 'WebHook'
      properties: {
        endpointUrl: '${engagementWebhook}/v1/engagement/events'
      }
    }
    eventDeliverySchema: 'EventGridSchema'
    filter: {
      includedEventTypes: [
        'billing.payment.verified'
        'billing.invoice.due'
      ]
    }
  }
}

output topicId string = topic.id
output topicName string = topicName
// The services publish with the topic access key (Key Vault secret
// `<prefix>-eventgrid-topic-key`, P-7.5). The key is read at deploy time:
//   az eventgrid topic key list --resource-group <rg> --name <topic>
// and stored in Key Vault by the deploy pipeline.
output topicKeyRetrieveCommand string = 'az eventgrid topic key list --resource-group ${resourceGroup().name} --name ${topicName}'
output billingSubscriptionEndpoint string = '${billingWebhook}/v1/billing/events'
output engagementSubscriptionEndpoint string = '${engagementWebhook}/v1/engagement/events'
