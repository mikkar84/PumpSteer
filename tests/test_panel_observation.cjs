const assert = require("node:assert/strict");
global.HTMLElement = class {};
let panel;
global.customElements = {
  get: () => undefined,
  define: (_, ctor) => { panel = Object.create(ctor.prototype); },
};
require("../custom_components/pumpsteer/frontend/pumpsteer-panel.js");
panel._entries = [{thermos:true}];
panel._entryIndex = 0;
const m = {
  status:"observation", forecast_start:"2026-12-13T01:00:00Z",
  initial_temperature:21, target_temperature:21, temperatures:[21.1,21],
  heat_fractions:[1,0], slot_hours:[.25,.75], prices:[-1,2],
  model:"calibrated_heat_rate", heat_rate_assumption:1.75,
};
for (const language of ["sv","en"]) {
  panel._hass = {language,config:{time_zone:"UTC"}};
  const html = panel._mpcSection({empc_observation:m});
  assert.match(html, /<svg/);
  assert.match(html, /01:00/);
  assert.match(html, /02:00/);
  assert.match(html, /width="91"/);
  assert.match(html, /Kalibrerat|Calibrated/);
  assert.doesNotMatch(html, /NaN|Infinity/);
  assert.doesNotMatch(panel._mpcSection({empc_observation:{...m,prices:[1]}}), /<svg/);
  assert.match(panel._diagnostics({pulse_observation:{status:"waiting"}}), /Pulse/);
  assert.doesNotMatch(panel._diagnostics({}), /Pulse/);
}
panel._hass = {language:"sv"};
const discovery = panel._diagnostics({pulse_observation:{status:"observation",discovery:true,suggested_step_w:2200}});
assert.match(discovery,/Föreslaget effektsteg/);
assert.doesNotMatch(discovery,/avslutade körningar/);
const stats = panel._diagnostics({spread_blocked:true,mpc_pi_comparison:{samples:2,mae_c:0.1},pulse_observation:{status:"waiting",discovery:false}});
assert.match(stats,/Under prisgränsen/);
assert.match(stats,/PI-drift/);
assert.match(stats,/Väntar på aktuella/);
assert.doesNotMatch(stats,/NaN|undefined/);

panel._hass = {language:"sv",config:{time_zone:"UTC"}};
const view = panel._diagnostics({heat_history:{mode:0,count:0,room:21,target:21,minutes:60,inside:30,now1:0,actual1:21,pred1:21,price:"<script>"}});
assert.match(view,/Komfortzon/);
assert.match(view,/0 träningspunkter/);
assert.doesNotMatch(view,/NaN|Infinity|<script>|Träningsprogress/);
