"""Enterprise process vocabularies for natural / adversarial flowchart labels.

Each domain: ordered step names (roughly in process order) and decisions
(question, commonsense Yes outcome, commonsense No outcome).
"""

DOMAINS = {
    "order_to_cash": {
        "exit": "Order cancelled",
        "steps": [
            "Receive order", "Check stock", "Reserve items", "Create invoice", "Pick items",
            "Pack parcel", "Print label", "Book courier", "Send tracking", "Update ledger",
            "Confirm delivery", "Close order", "Log sale", "Notify warehouse", "Apply discount",
            "Calculate tax", "Email receipt", "Archive order", "Review margin", "Update CRM",
            "Schedule pickup", "Weigh parcel",
        ],
        "decisions": [
            ("Payment OK?", "Ship order", "Retry payment"),
            ("In stock?", "Allocate stock", "Backorder item"),
            ("Address valid?", "Generate label", "Ask for address"),
            ("Fraud flag?", "Hold order", "Release order"),
            ("Express?", "Priority dispatch", "Standard dispatch"),
            ("Credit limit OK?", "Approve credit", "Request prepayment"),
            ("Delivered?", "Mark complete", "Open trace"),
            ("Return request?", "Issue refund", "Keep sale"),
        ],
    },
    "loan_approval": {
        "exit": "Loan declined",
        "steps": [
            "Receive application", "Collect payslips", "Verify identity", "Pull credit report",
            "Assess income", "Value property", "Draft offer", "Send offer", "Sign agreement",
            "Disburse funds", "Set up repayments", "Archive file", "Notify applicant",
            "Calculate rate", "Assign officer", "Check employment", "Record collateral",
            "Prepare summary", "Update core system", "Send welcome pack", "Review terms",
            "Log decision",
        ],
        "decisions": [
            ("Credit score OK?", "Approve loan", "Reject loan"),
            ("Documents complete?", "Start assessment", "Request documents"),
            ("Income verified?", "Confirm affordability", "Flag income gap"),
            ("Offer accepted?", "Book disbursal", "Close application"),
            ("High risk?", "Senior review", "Auto approve"),
            ("Collateral OK?", "Accept collateral", "Ask for guarantor"),
            ("Signed?", "Release funds", "Send reminder"),
            ("Existing customer?", "Use saved profile", "Create profile"),
        ],
    },
    "kyc": {
        "exit": "Onboarding stopped",
        "steps": [
            "Collect ID", "Capture selfie", "Read passport chip", "Check address proof",
            "Screen sanctions", "Screen PEP list", "Score risk", "Open account", "Assign tier",
            "Send welcome email", "Record consent", "Store documents", "Notify compliance",
            "Set limits", "Activate card", "Log audit trail", "Verify phone", "Verify email",
            "Check device", "Create customer ID", "Schedule review", "Update registry",
        ],
        "decisions": [
            ("ID valid?", "Accept ID", "Reject ID"),
            ("Sanctions hit?", "Freeze onboarding", "Clear screening"),
            ("Face match?", "Confirm identity", "Manual review"),
            ("Risk high?", "Enhanced due diligence", "Standard due diligence"),
            ("Address matches?", "Confirm address", "Request new proof"),
            ("Minor?", "Require guardian", "Allow sign up"),
            ("Docs expired?", "Request renewal", "Accept documents"),
            ("Consent given?", "Proceed onboarding", "Pause onboarding"),
        ],
    },
    "it_ticket": {
        "exit": "Ticket rejected",
        "steps": [
            "Log ticket", "Categorise issue", "Set priority", "Assign engineer", "Contact user",
            "Collect logs", "Reproduce issue", "Apply fix", "Test fix", "Update ticket",
            "Notify user", "Close ticket", "Write KB article", "Check SLA", "Remote session",
            "Reset password", "Order hardware", "Deploy patch", "Run diagnostics",
            "Survey user", "Link problem record", "Review change",
        ],
        "decisions": [
            ("Resolved?", "Close incident", "Reopen incident"),
            ("Known issue?", "Apply workaround", "Investigate cause"),
            ("Urgent?", "Page on-call", "Add to queue"),
            ("User confirms fix?", "Mark resolved", "Escalate ticket"),
            ("Needs hardware?", "Raise purchase", "Fix remotely"),
            ("Change approved?", "Schedule change", "Revise change"),
            ("Security issue?", "Alert SOC", "Normal handling"),
            ("Within SLA?", "Continue work", "Notify manager"),
        ],
    },
    "hiring": {
        "exit": "Candidate rejected",
        "steps": [
            "Open requisition", "Post job", "Screen CVs", "Phone screen", "Send assessment",
            "Schedule interview", "Panel interview", "Collect feedback", "Check references",
            "Prepare offer", "Send contract", "Background check", "Plan onboarding",
            "Order laptop", "Create accounts", "Assign buddy", "Day one welcome",
            "Update ATS", "Notify hiring manager", "Book meeting room", "Archive CVs",
            "Record salary",
        ],
        "decisions": [
            ("Passed screen?", "Invite to interview", "Send regret email"),
            ("Offer accepted?", "Start onboarding", "Reopen search"),
            ("References OK?", "Confirm hire", "Withdraw offer"),
            ("Budget approved?", "Publish role", "Pause hiring"),
            ("Test passed?", "Book final round", "Decline candidate"),
            ("Visa needed?", "Start sponsorship", "Skip sponsorship"),
            ("Salary in band?", "Issue offer", "Seek approval"),
            ("Background clear?", "Grant access", "Hold start date"),
        ],
    },
}
