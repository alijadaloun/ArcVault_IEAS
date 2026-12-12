---
document_id: KB-AUTH
title: Authentication and SSO Guidelines
version: "1.0"
company_id: ALL
access_level: PUBLIC
---
SYNTHETIC DOCUMENT — fictional company ArcVault.

## Single sign-on
SSO is available on the Business and Enterprise plans. ArcVault supports SAML 2.0 identity providers, including Okta, Azure AD and Google Workspace. To set up Okta: create a SAML app in Okta, paste the ArcVault ACS URL and Entity ID, upload the Okta metadata XML in ArcVault under Settings > Security > SSO, then test with one user before enforcing SSO for everyone.

## HTTP 403 errors
A 403 error at sign-in usually means the user's role lacks access to the workspace, the account is suspended, or SSO is enforced and the user signed in with a password. Admins should check the user's role and SSO status first. If many users get 403 errors at the same time, report it as a possible incident.
