# Telegram API capabilities and constraints

This document is a decision record, not a promise that every Telegram surface exposes every field.

## Bot API

The Bot API can manage invite links for chats where the bot has the required administrator rights. It can receive membership-related updates when configured with the relevant update types and permissions. Join attribution must be based on the invite-link data Telegram actually returns.

The Bot API does not provide a universal search endpoint for all public groups and does not provide unrestricted access to every group's member list.

## MTProto

MTProto is a separate client API with account-level authorization and method-specific access constraints. Having a logged-in user account does not grant unrestricted access to member lists or private profile attributes.

Any future MTProto integration must be limited to documented, permitted workflows and must not be used to harvest third-party member lists or evade privacy controls.

## Personal attributes

Age, country of residence and precise location must not be inferred from usernames, display names, photos, language, or group membership. Such fields may only be used when users voluntarily provide them for a clearly stated purpose.

## Invite policy

Campaign links are for opt-in acquisition. The system must not send unsolicited bulk messages, automate invitations to scraped users, or attempt to bypass Telegram anti-spam or rate-limit controls.

## Required verification before implementation

For every Telegram method used, record:
- official method name and documentation URL;
- required account/bot type and permissions;
- relevant update types;
- returned fields and known limitations;
- rate-limit/error handling;
- automated contract tests or recorded manual verification.


## RSS/Atom discovery adapter

The bot does not have a Telegram Bot API method for global public-community search. The application therefore supports a constrained directory-feed adapter: an operator must register an HTTPS RSS/Atom feed whose exact hostname is included in `DISCOVERY_ALLOWED_HOSTS`. There are no default sources. When an exact host allowlist is configured, a bounded background scheduler scans enabled feeds at startup and on the configured interval; administrators can also scan manually and disable sources. Redirects are disabled; DNS answers must be globally routable; requests are bounded by a ten-second timeout and one MiB maximum response; XML DTD/entity declarations are rejected. Only public `t.me/<username>` links pass catalog normalization. Imported records remain pending and require human evidence-based verification. This adapter does not crawl arbitrary websites, inspect members, or infer audience characteristics.
