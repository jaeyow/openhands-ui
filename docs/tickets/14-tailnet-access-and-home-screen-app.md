# 14: Tailnet access and home-screen app

**What to build:** A Tailscale container serves the app over HTTPS on the Owner's tailnet. The app refuses requests that do not arrive through it. The iPad can install it to the home screen.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] App reachable at the tailnet HTTPS address and not on any public interface
- [ ] Requests from other networks are refused (test)
- [ ] Web app manifest and icons allow home-screen install
- [ ] Tailscale auth key and tailnet name come from config
- [ ] Screenshot or recording of the installed app on an iPad-sized viewport
