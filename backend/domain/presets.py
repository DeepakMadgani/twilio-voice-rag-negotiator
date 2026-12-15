"""Pre-loaded dispute scenarios and sample policy contracts for 1-click judge testing."""

PRESET_SCENARIOS = [
    {
        "id": "preset-isp-late-fee",
        "title": "Apex Fiber Internet — $45 Late Fee Waiver",
        "provider": "Apex Fiber Communications",
        "category": "Telecom & Billing",
        "goal": "Waive the $45 late fee and obtain a $20 service outage credit for 36 hours of downtime.",
        "target_amount": 65.0,
        "caller_phone": "",
        "rep_sample_lines": [
            "Sorry, the $45 late fee is system-generated and completely non-refundable.",
            "Our policy doesn't allow credits for brief service interruptions.",
            "Wait—hold on, what if I offer a one-time $25 courtesy credit instead?",
        ],
        "policy_title": "Apex Fiber Residential Service Agreement (2026)",
        "policy_text": (
            "§2.1 Billing Grace Period: Customers in good standing for 12+ consecutive months are eligible for one automatic late-fee waiver per calendar year upon request.\n"
            "§4.2 Service Outage Credit: Verified broadband outages exceeding 24 continuous hours entitle the subscriber to a minimum $20 prorated SLA credit on the next billing cycle.\n"
            "§6.4 Escalation & Retention: Billing specialists are authorized to approve goodwill adjustments up to $75 without supervisor sign-off when SLA thresholds are documented.\n"
            "§8.1 Dispute Resolution: No cancellation penalty applies if unresolved billing errors exceed 15 business days."
        ),
    },
    {
        "id": "preset-saas-renewal",
        "title": "CloudSuite Pro — $180 Auto-Renewal Refund",
        "provider": "CloudSuite Software Inc.",
        "category": "SaaS Subscription",
        "goal": "Cancel annual auto-renewal and recover the $180 charge billed without a 7-day reminder.",
        "target_amount": 180.0,
        "caller_phone": "",
        "rep_sample_lines": [
            "Annual plans are non-refundable once the renewal date has passed.",
            "You agreed to auto-renewal when you signed up last year.",
            "I can refund 50% ($90) if you keep a monthly starter seat.",
        ],
        "policy_title": "CloudSuite Master Subscription Terms",
        "policy_text": (
            "§3.1 Renewal Notice Mandate: CloudSuite must dispatch an email renewal reminder at least 7 days prior to annual auto-billing.\n"
            "§3.3 Grace Refund Window: If a renewal reminder was not delivered or cancellation occurs within 14 days of renewal with zero post-renewal usage, a 100% refund applies.\n"
            "§5.2 Account Closure: Subscribers requesting cancellation may not be placed on paid retention tiers without explicit written or PIN-verified authorization."
        ),
    },
    {
        "id": "preset-airline-voucher",
        "title": "AeroLink Airlines — $120 Delay Compensation",
        "provider": "AeroLink Aviation",
        "category": "Travel & Compensation",
        "goal": "Claim $120 meal/rebooking reimbursement for a 5-hour controllable mechanical delay.",
        "target_amount": 120.0,
        "caller_phone": "",
        "rep_sample_lines": [
            "We only issue $25 travel vouchers for delays under six hours.",
            "Delays caused by air traffic are outside airline responsibility.",
            "Let me check—for a mechanical delay we can approve a $120 cash reimbursement.",
        ],
        "policy_title": "AeroLink Passenger Customer Commitment",
        "policy_text": (
            "§1.4 Controllable Delays: Mechanical or crew-scheduling delays exceeding 3 hours qualify passengers for direct meal and ground transport reimbursement up to $150.\n"
            "§2.2 Cash vs Voucher Option: Passengers may decline travel credits and request direct payment-method reimbursement for controllable delays over 4 hours.\n"
            "§4.0 Reference Number Requirement: All approved compensation adjustments must generate a written confirmation ID via SMS or email."
        ),
    },
]
