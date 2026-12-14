# Driver Sense dashboard design

The three dashboards use Operate mode. Drivers run short sessions, employees
supervise and review, and admins manage access and data.

The shared design follows the monitoring dashboard. All roles use the same
indigo sidebar, violet primary actions, neutral surfaces, page header, account
controls, typography, card borders, input sizes and responsive navigation.
Light and dark mode share the existing tokens in monitor/web_ui/app.css.

Shared navigation is authored in monitor/web_ui/navigation.html. Shell spacing
and dashboard component rules live in monitor/web_ui/dashboard.css. Dashboard
navigation behavior lives in dashboard.js with role-specific controllers.

Desktop uses a 222px sidebar. Below 820px, navigation moves to a horizontally
scrollable bottom bar. Keep active navigation visible and keyboard accessible.
Use familiar labels and expose only tasks permitted for the signed-in role.

Use Segoe UI/system sans across headings and body. Page introductions use 26px,
section titles 20px, body 15px, compact controls 14px. Use 15px card radii,
8px control radii, 22px card padding and 28px top content spacing.
Data tables scroll within their containers.

Driver navigation has Overview, Monitoring and My sessions. Monitoring remains
active when the driver changes tabs. Session links open the relevant history
entry. Admin and employee feature availability follows existing permissions.

Preserve experimental scoring, recordings, interactive charts and all data.
UI layout changes must not add frame processing, video streams or polling.

Theme switching uses a 44px circular sun/moon switch in the shared account
controls. Icon rotation, scale and a bounded 3px blur take 300ms. The palette and foreground change together, followed by a subtle 280ms
surface settling animation only following a click. This avoids the low-contrast
midpoint caused by interpolating opposing text and background colors. Reduced motion uses a brief opacity change
without movement. Avoid full-page blur, snapshots or continuous animation so
monitoring remains usable. New clicks interrupt and reverse the current state.

Use separate solid action/status fills and light status foregrounds in dark
mode. Teal text on dark surfaces must use the bright success color, while
white-on-teal telltale panels retain the dark solid fill. Keep behavior chart
categories consistent across roles and themes.

Account entry stays in Operate mode and extends the violet dashboard identity.
Login, registration and first-admin setup share auth.css, loaded only on these
pages. Desktop pairs a lavender welcome panel and geometric route motif with
a plain, centered form, limited to 390px. Keep the existing Driver Sense logo,
system typography, password controls and account endpoints. Sign-in and
registration links use a segmented navigation with aria-current. Submission
buttons show progress and restore their labels on failure.

Below 820px, the welcome panel becomes a short heading; supporting copy and
decorative route are hidden to prioritize the form. Inputs use 16px text and
50px targets. Dark mode uses a muted plum panel and the shared theme tokens.
The route enters once on desktop, with no animation under reduced motion.
