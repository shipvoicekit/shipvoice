"""The integration contract: a vendor a client connects in the console.

An integration runs in the Control Plane, never in a call. It is one entry
point in the 'shipvoice.integrations' group, named 'integration.<id>', and
its object is built with 'Integration(...)':

    from shipvoice_sdk.integrations import Field, Integration, Outcome

    async def test(http, values):
        ...
        return Outcome(ok=True, message="Connected to Acme.")

    plugin = Integration(id="acme", name="Acme", test=test,
                         fields=(Field("api_key", "API key", secret=True),))

What the host lends one connection is a 'Context': its own values, an HTTP
client, its own state store and the host actions it may take. Never the
install's keys, another connection's values, or a database session.
"""

from shipvoice_sdk.integrations.contract import (
    EVERY_CALL,
    GROUP,
    PICKED,
    SLOT,
    Context,
    Every,
    Field,
    Hook,
    HookRequest,
    HookResponse,
    HostActions,
    Integration,
    IntegrationPlugin,
    Lead,
    Outcome,
    Param,
    Reach,
    Route,
    RouteRequest,
    Tool,
    Way,
)
from shipvoice_sdk.integrations.crm import (
    CALL_NOTES,
    CallLog,
    ContactSync,
    Crm,
    CrmPipelines,
    CrmRefused,
    Deal,
    Person,
    Pipeline,
    Session,
    Watch,
)
from shipvoice_sdk.integrations.events import (
    CALL_ENDED,
    CARD_MOVED,
    CONTACT_CHANGED,
    EVENTS,
    CallEnded,
    CardMoved,
    ContactChanged,
)
from shipvoice_sdk.integrations.forms import (
    FormLead,
    FormPage,
    FormsRefused,
    LeadForm,
    LeadForms,
)
from shipvoice_sdk.integrations.market import (
    COMPANY,
    PEOPLE,
    PERSON,
    SIMILAR_COMPANIES,
    USES,
    WORK_EMAIL,
    X_PROFILE,
    CatalogUnreachable,
    Market,
    MarketTool,
    Paid,
)
from shipvoice_sdk.integrations.outreach import (
    Campaign,
    Click,
    Email,
    EmailLead,
    EmailPage,
    Mailbox,
    MailboxDay,
    NewCampaign,
    Outreach,
    OutreachRefused,
    OutreachUnreachable,
    Step,
    Variant,
    Window,
)
from shipvoice_sdk.integrations.state import Entry, StaleWrite, State, update

__all__ = [
    "CALL_ENDED",
    "CALL_NOTES",
    "CARD_MOVED",
    "COMPANY",
    "CONTACT_CHANGED",
    "EVENTS",
    "EVERY_CALL",
    "GROUP",
    "PEOPLE",
    "PERSON",
    "PICKED",
    "SIMILAR_COMPANIES",
    "SLOT",
    "USES",
    "WORK_EMAIL",
    "X_PROFILE",
    "CallEnded",
    "CallLog",
    "Campaign",
    "CardMoved",
    "CatalogUnreachable",
    "Click",
    "ContactChanged",
    "ContactSync",
    "Context",
    "Crm",
    "CrmPipelines",
    "CrmRefused",
    "Deal",
    "Email",
    "EmailLead",
    "EmailPage",
    "Entry",
    "Every",
    "Field",
    "FormLead",
    "FormPage",
    "FormsRefused",
    "Hook",
    "HookRequest",
    "HookResponse",
    "HostActions",
    "Integration",
    "IntegrationPlugin",
    "Lead",
    "LeadForm",
    "LeadForms",
    "Mailbox",
    "MailboxDay",
    "Market",
    "MarketTool",
    "NewCampaign",
    "Outcome",
    "Outreach",
    "OutreachRefused",
    "OutreachUnreachable",
    "Paid",
    "Param",
    "Person",
    "Pipeline",
    "Reach",
    "Route",
    "RouteRequest",
    "Session",
    "StaleWrite",
    "State",
    "Step",
    "Tool",
    "Variant",
    "Watch",
    "Way",
    "Window",
    "update",
]
