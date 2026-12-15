import { Page, Section, Text, Table, Segmented, Callout, Equation, useState } from "grok/canvas";

// nfl-advisor-model-record: ATS 0-4-0 totals 1-1-0
// nfl-advisor-current-shade: -0.37 base-home: 0.575

type Team = { name: string; rec: string; pd: number; ovr: number; off: number; def: number; qb: string };
type QBRow = [string, string, string, string, string];
type View = "Overall" | "Offense" | "Defense";

const TEAMS: Team[] = [
  { name: "San Francisco 49ers", rec: "11-1", pd: 123, ovr: 8.9, off: 7.1, def: 1.7, qb: "Brock Purdy" },
  { name: "Buffalo Bills", rec: "10-2", pd: 106, ovr: 7.5, off: 6.2, def: 1.3, qb: "Josh Allen" },
  { name: "Kansas City Chiefs", rec: "9-3", pd: 112, ovr: 7.1, off: 2.5, def: 4.6, qb: "Patrick Mahomes" },
  { name: "Chicago Bears", rec: "10-2", pd: 87, ovr: 6.9, off: 4.7, def: 2.2, qb: "Caleb Williams" },
  { name: "Los Angeles Rams", rec: "7-5", pd: 67, ovr: 5.9, off: 1.5, def: 4.4, qb: "Matthew Stafford" },
  { name: "Jacksonville Jaguars", rec: "8-4", pd: 119, ovr: 5.6, off: 3.1, def: 2.5, qb: "Trevor Lawrence" },
  { name: "Seattle Seahawks", rec: "7-5", pd: 71, ovr: 5.6, off: 0.5, def: 5.0, qb: "Sam Darnold" },
  { name: "Minnesota Vikings", rec: "9-3", pd: 52, ovr: 5.3, off: -0.4, def: 5.7, qb: "Kirk Cousins" },
  { name: "Detroit Lions", rec: "9-3", pd: 72, ovr: 5.2, off: 5.0, def: 0.2, qb: "Jared Goff" },
  { name: "Cincinnati Bengals", rec: "8-4", pd: 76, ovr: 4.5, off: 4.2, def: 0.3, qb: "Joe Burrow" },
  { name: "Denver Broncos", rec: "9-3", pd: 35, ovr: 3.0, off: 1.2, def: 1.8, qb: "Bo Nix" },
  { name: "Houston Texans", rec: "5-7", pd: 37, ovr: 2.3, off: 1.3, def: 1.0, qb: "C.J. Stroud" },
  { name: "Green Bay Packers", rec: "7-5", pd: 5, ovr: 1.9, off: 1.2, def: 0.7, qb: "Jordan Love" },
  { name: "Tampa Bay Buccaneers", rec: "4-8", pd: 4, ovr: 1.5, off: 0.0, def: 1.5, qb: "Baker Mayfield" },
  { name: "New York Giants", rec: "7-4-1", pd: 6, ovr: 0.5, off: 0.6, def: -0.1, qb: "J.J. McCarthy" },
  { name: "Dallas Cowboys", rec: "5-8", pd: -2, ovr: 0.3, off: 5.3, def: -5.0, qb: "Dak Prescott" },
  { name: "Pittsburgh Steelers", rec: "8-4", pd: 38, ovr: -0.4, off: -3.1, def: 2.7, qb: "Mason Rudolph" },
  { name: "Carolina Panthers", rec: "6-6", pd: -10, ovr: -0.8, off: 2.4, def: -3.2, qb: "Bryce Young" },
  { name: "Washington Commanders", rec: "5-6-1", pd: -22, ovr: -1.0, off: 0.0, def: -1.0, qb: "Jayden Daniels" },
  { name: "New England Patriots", rec: "7-5", pd: 6, ovr: -2.3, off: -3.1, def: 0.8, qb: "Tommy DeVito" },
  { name: "Cleveland Browns", rec: "7-5", pd: -18, ovr: -2.7, off: -3.7, def: 1.0, qb: "Shedeur Sanders" },
  { name: "Baltimore Ravens", rec: "4-8", pd: -55, ovr: -3.2, off: -1.6, def: -1.6, qb: "Jacoby Brissett" },
  { name: "New Orleans Saints", rec: "3-9", pd: -65, ovr: -4.3, off: -2.9, def: -1.4, qb: "Spencer Rattler" },
  { name: "Atlanta Falcons", rec: "3-9", pd: -79, ovr: -4.4, off: -3.6, def: -0.8, qb: "Andy Dalton" },
  { name: "Indianapolis Colts", rec: "3-9", pd: -90, ovr: -4.5, off: -1.7, def: -2.9, qb: "Anthony Richardson Sr." },
  { name: "New York Jets", rec: "4-8", pd: -46, ovr: -4.8, off: -2.7, def: -2.2, qb: "Geno Smith" },
  { name: "Las Vegas Raiders", rec: "5-7", pd: -49, ovr: -4.9, off: -0.5, def: -4.4, qb: "Fernando Mendoza" },
  { name: "Los Angeles Chargers", rec: "1-11", pd: -131, ovr: -5.1, off: -3.1, def: -2.0, qb: "Justin Herbert" },
  { name: "Philadelphia Eagles", rec: "4-8", pd: -70, ovr: -5.9, off: -4.6, def: -1.2, qb: "Joe Milton III" },
  { name: "Tennessee Titans", rec: "2-10", pd: -103, ovr: -7.2, off: -2.8, def: -4.4, qb: "Cam Ward" },
  { name: "Arizona Cardinals", rec: "4-9", pd: -141, ovr: -9.6, off: -4.6, def: -5.1, qb: "Kedon Slovis" },
  { name: "Miami Dolphins", rec: "1-11", pd: -135, ovr: -10.6, off: -8.5, def: -2.1, qb: "Kyle McCord" },
];

const BOARD: string[][] = [
  ["KC at LAR (final: KC 17, LAR 10)", "Thu Dec 3, 5:15 PM PT", "KC −1.2", "LAR +1.5 (capped from +1.8)", "LAR −0.3", "KC −1.5 (close)", "", "41.5 (raw)", "", "43.5", "Before logging"],
  ["DET at ATL", "Sun 10:00 AM PT", "DET −7.4", "0.0", "DET −7.4", "DET −6.5", "0.9 DET", "49.6", "−4.9", "54.5", "Under 53.5 (logged; now 54.5)"],
  ["JAX at CHI", "Sun 10:00 AM PT", "JAX −0.8", "JAX +0.35", "JAX −1.1", "CHI −3", "4.1 JAX", "48.0", "+5.5", "42.5", "JAX +3"],
  ["CIN at CLE", "Sun 10:00 AM PT", "CIN −10.3", "CIN +0.25 (rain eased)", "CIN −10.5", "CIN −7", "3.5 CIN", "42.6", "+3.1", "39.5", "Pass"],
  ["WSH at TEN", "Sun 10:00 AM PT", "WSH −7.3", "TEN +1.00 (rain dropped)", "WSH −6.3", "WSH −3.5", "2.8 WSH", "45.5", "+4.0", "41.5", "WSH −3.5"],
  ["GB at NO", "Sun 10:00 AM PT", "GB −5.3", "NO +0.60", "GB −4.7", "GB −6", "1.3 NO", "40.5", "−4.0", "44.5", "Under 44.5 (new Sun)"],
  ["SF at NYG", "Sun 10:00 AM PT", "SF −8.1", "NYG +1.20", "SF −6.9", "SF −7", "0.1", "48.8", "+1.3", "47.5", "Pass"],
  ["LAC at TB", "Sun 10:00 AM PT", "TB −6.5", "TB +0.60", "TB −7.1", "TB −6", "1.1 TB", "41.7", "+0.2", "41.5", "Pass"],
  ["MIA at DEN", "Sun 1:05 PM PT", "DEN −12.1", "DEN +0.90", "DEN −13.0", "DEN −17.5", "4.5 MIA", "34.5", "−3.0", "37.5", "MIA +16.5 (logged; now +17.5)"],
  ["PHI at ARI", "Sun 1:05 PM PT", "PHI −4.8", "ARI +0.20", "PHI −4.6", "PHI −3.5", "1.1 PHI", "35.8", "−2.7", "38.5", "Pass"],
  ["CAR at MIN", "Sun 1:25 PM PT", "MIN −5.5", "MIN +1.50 (capped)", "MIN −7.0", "MIN −7", "0.0", "42.3", "−2.2", "44.5", "Pass"],
  ["BUF at NE", "Sun 1:25 PM PT", "BUF −11.5", "BUF +0.20", "BUF −11.7", "BUF −8.5", "3.2 BUF", "43.3", "−1.2", "44.5", "Pass"],
  ["HOU at PIT", "Sun 5:20 PM PT", "HOU −3.6", "PIT +1.50 (capped)", "HOU −2.1", "HOU −2.5", "0.4 PIT", "39.7", "+3.2", "36.5", "Pass"],
  ["DAL at SEA", "Mon 5:15 PM PT", "SEA −3.9", "SEA +0.80", "SEA −4.7 (logged −4.0)", "SEA −6", "1.3 DAL", "53.7", "+2.2", "51.5", "Pass today (DAL +7 logged Sat)"],
];

const ITEMS: string[][] = [
  ["KC at LAR", "LAR: turf +0.2, other conf +0.2, home TNF +0.4, KC night Central +0.6, KC 3rd away in 4 +0.4", "Indoor"],
  ["DET at ATL", "DET: turf +0.2; ATL: losing streak +0.2", "Indoor"],
  ["JAX at CHI", "JAX: turf +0.2, hard rain +0.75; CHI: other conf +0.2, JAX 3rd away in 4 +0.4", "Sun 8:02 AM PT: 48-50F, precip 2.9 mm/h at kickoff easing to 0.7, wind 9-17 mph (gusts to 37)"],
  ["CIN at CLE", "CLE: turf +0.2; CIN: division +0.2, rain +0.25 (was hard rain)", "Sun 8:02 AM PT: 59-61F, precip 0-1.1 mm/h, wind 14-19 mph (gusts to 39)"],
  ["WSH at TEN", "TEN: turf +0.2, other conf +0.2, losing streak +0.2, WSH 3rd away in 4 +0.4 (WSH rain item dropped Sun)", "Sun 8:02 AM PT: 70-72F, no precip in window, wind 5-10 mph (gusts to 25)"],
  ["GB at NO", "NO: turf +0.2, losing streak +0.2, GB 3rd away in 4 +0.4; GB: losing streak +0.2", "Indoor"],
  ["SF at NYG", "NYG: turf +0.2, SF 2000+ mi +0.2, SF early West +0.4, SF 3rd away in 4 +0.4", "Sun 8:02 AM PT: 45-47F, dry, wind 6-8 mph (gusts to 20)"],
  ["LAC at TB", "TB: turf +0.2, other conf +0.2, losing streak +0.2, LAC 2000+ mi +0.2, LAC early West +0.4; LAC: bounce back +0.4, losing streak +0.2", "80F, precip 0.0 mm/h, wind 8 mph (gusts to 14)"],
  ["MIA at DEN", "MIA: turf +0.2, losing streak +0.2; DEN: bounce back +0.4, MIA 3rd away in 4 +0.4, MIA warm to cold +0.5", "Sun 8:02 AM PT: 32-35F, dry, no snow in window, wind 2-4 mph"],
  ["PHI at ARI", "PHI: turf +0.2; ARI: losing streak +0.2, PHI 2000+ mi +0.2", "Indoor"],
  ["CAR at MIN", "CAR: turf +0.2; MIN: CAR off MNF +1.6, CAR 3rd away in 4 +0.4", "Indoor"],
  ["BUF at NE", "NE: turf +0.2; BUF: division +0.2, short trip +0.2", "40F, precip 0.0 mm/h, wind 5 mph (gusts to 18)"],
  ["HOU at PIT", "PIT: turf +0.2, home SNF +0.8, HOU off home OT +0.8; HOU: rain +0.25", "Sun 8:02 AM PT: 57-58F, 3.6 mm/h rain at kickoff then dry, wind 16-28 mph (gusts to 53)"],
  ["DAL at SEA", "DAL: turf +0.2; SEA: home MNF +0.4, DAL night Central +0.6", "47F, precip 0.0 mm/h, wind 10 mph (gusts to 22)"],
];

const PICKS: string[][] = [
  ["MIA at DEN", "Sun Dec 6, 1:05 PM PT", "MIA +16.5", "DEN −16.5 (DraftKings via ESPN, Sat 1:06 PM PT; unchanged 1:52 PM PT)", "DEN −13.0", "3.5", "Loss · DEN 41, MIA 10; lost by 14.5 · close DEN −16.5, CLV 0 · Ian placed", "Verified 1:52 PM PT"],
  ["JAX at CHI", "Sun Dec 6, 10:00 AM PT", "JAX +3", "CHI −3 (DraftKings via ESPN, Sat 1:06 PM PT; unchanged 1:52 PM PT)", "JAX −1.1", "4.1", "Loss · CHI 27, JAX 9; lost by 15 · close CHI −3, CLV 0 · Ian placed", "Verified 1:52 PM PT"],
  ["WSH at TEN", "Sun Dec 6, 10:00 AM PT", "WSH −3.5", "WSH −3.5 (DraftKings via ESPN, Sat 1:06 PM PT; unchanged 1:52 PM PT)", "WSH −6.5", "3.0", "Loss · TEN 27, WSH 20; lost by 10.5 · close WSH −3.5, CLV 0 · Ian placed", "Verified 1:52 PM PT"],
  ["DAL at SEA", "Mon Dec 7, 5:15 PM PT", "DAL +7", "SEA −7 (DraftKings via ESPN, Sat 1:06 PM PT; unchanged 1:52 PM PT)", "SEA −4.0", "3.0", "Loss · SEA 36, DAL 10; lost by 19 · close SEA −6.5, CLV +0.5 · Ian placed", "Corrected 1:52 PM PT; Ferguson inactive Monday, as expected"],
  ["GB at NO", "Sun Dec 6, 10:00 AM PT", "Under 44.5", "O/U 44.5 (DraftKings via ESPN, Sun 8:01 AM PT)", "40.5 (raw 43.4, shaded −2.9)", "4.0", "Loss · GB 33, NO 20; total 53, lost by 8.5 · close 44.5, CLV 0 · not placed", "Not run: Jev tools not loaded this run; line read direct from ESPN odds feed"],
  ["DET at ATL", "Sun Dec 6, 10:00 AM PT", "Under 53.5", "O/U 53.5 (DraftKings via ESPN, Sat 1:06 PM PT; unchanged 1:52 PM PT)", "49.6 (raw 52.5, shaded −2.9)", "3.9", "Win · DET 20, ATL 12; total 32, won by 21.5 · close 54.5, CLV +1.0 · Ian placed", "Line verified; Penix tag and Dalton contingency unconfirmed (Jev review)"],
];

const OWN_BETS: string[][] = [
  ["SF at NYG", "SF −6.5", "Won · SF 33, NYG 23; covered by 3.5", "SF −6.9 (pass, gap 0.1)", "SF −7 (0.5 better than close)", "Unknown", "Neutral, no lean"],
  ["KC at LAR (Thu)", "KC +2.5", "Won · KC 17, LAR 10; covered by 9.5", "LAR −0.3 (pass)", "KC −1.5 (4.0 better than close; bet time not recorded)", "Unknown", "Value on KC side, below lean bar"],
  ["HOU at PIT", "PIT moneyline", "Won · PIT 13, HOU 10 (final); odds unknown so no payout figure", "HOU −2.1 (pass)", "HOU −2.5", "Unknown", "Against the model side"],
];

const POSTMORTEM: string[][] = [
  ["MIA +16.5", "Mostly the model (a)", "DEN 397 yds, 5.7 ypp, 9 of 13 on third down, 37:23 TOP, 5 of 5 in the red zone. MIA 177 yds, 3.8 ypp, 1 of 10 on third down, 4 sacks. Turnovers 0-0, no return TDs. DEN won by 31 vs our 13; the market was 14.5 low too.", "DEN −16.5, CLV 0"],
  ["JAX +3", "Mostly variance (c)", "JAX turned it over 4 times (3 INT, 1 kick-return fumble) vs 0. 13 of CHI's 27 points came on short fields after those (drive starts at JAX 26, 32 and 47). Odunze hit 49 and 44 yard TDs. JAX had 3.8 ypp and went 3 of 16 on third down, so the offense rating is a fair question.", "CHI −3, CLV 0"],
  ["WSH −3.5", "Game-specific (b), plus a big play (c)", "Daniels hurt his left ankle on WSH's third play, returned, then was ruled out for the second half (ESPN play text; X posts). Mariota played on no practice reps. With Mariota (4.0 pts in our table) our number is about WSH −2.3, so the lean goes away. TEN: Tate 83-yd TD on the first snap, 37:59 TOP, Mariota strip-sack with 8:39 left. WSH offense still had 6.3 ypp.", "WSH −3.5, CLV 0"],
  ["GB–NO Under 44.5", "The shade (a), plus a fumble TD (c)", "GB 415 yds at 7.0 ypp, Love 325 yds, Watson 57-yd TD. NO ran 41 times for 246 yds. NO fumbled an aborted snap at its own 12 and GB scored on a 9-yd drive. The raw formula said 43.4 vs the 44.5 market; the Under existed only because of the −2.9 shade.", "44.5, CLV 0"],
  ["DET–ATL Under 53.5 (won)", "Win, limited credit", "32 points with 2 ATL INTs, a DET safety and a missed 63-yd FG. Dalton played nearly all snaps; Penix threw one pass.", "54.5, CLV +1.0"],
];

const PASSES: string[][] = [
  ["CIN at CLE", "CIN −10.5", "CIN −7", "3.5 (1.8 with a 1.5 home edge)", "CIN", "CLE 27, CIN 10", "Direction lost by 24"],
  ["BUF at NE", "BUF −11.7", "BUF −8.5", "3.2 (1.5 with a 1.5 home edge)", "BUF", "NE 26, BUF 24", "Direction lost by 10.5"],
  ["GB at NO", "GB −4.7", "GB −6", "1.3", "NO", "GB 33, NO 20", "Direction lost (NO +6, lost by 7)"],
  ["LAC at TB", "TB −7.1", "TB −6", "1.1", "TB", "TB 20, LAC 12", "Direction won by 2"],
  ["PHI at ARI", "PHI −4.6", "PHI −3.5", "1.1", "PHI", "ARI 39, PHI 38", "Direction lost by 4.5"],
  ["DET at ATL", "DET −7.4", "DET −6.5", "0.9", "DET", "DET 20, ATL 12", "Direction won by 1.5"],
  ["SF at NYG", "SF −6.9", "SF −7", "0.1", "NYG", "SF 33, NYG 23", "Direction lost by 3"],
  ["CAR at MIN", "MIN −7.0", "MIN −7", "0.0", "None", "MIN 30, CAR 17", "No side"],
  ["HOU at PIT", "HOU −2.1", "HOU −2.5", "0.4", "PIT", "PIT 13, HOU 10", "Direction won (PIT +2.5 covered by 5.5)"],
];

const PASS_BUCKETS: string[][] = [
  ["0–1", "2-1 (DET, HOU–PIT won; SF lost)", "0-1 (LAC–TB Over)"],
  ["1–2", "1-2 (TB won; PHI, GB lost)", "1-1 (SF–NYG Over won, BUF–NE Under lost)"],
  ["2–3", "0-1 (WSH at 2.8 on the card; 3.0 as logged)", "0-2 (PHI–ARI and CAR–MIN Unders)"],
  ["3+", "0-4 (MIA, JAX, CIN, BUF)", "2-5 (DET, WSH won; JAX, CIN, GB, MIA, HOU–PIT lost)"],
];

const REASONS: string[][] = [
  ["MIA +16.5", "Denver is 8-3 on a +4 point differential with an offense rated +0.3. Laying 16.5 with a 36.5 total asks for about 26-10. Against: MIA RT Austin Jackson and P Pinion out. Saturday add: RB RJ Harvey activated from IR, still questionable. Weather verified: morning snow, 27-34F, little wind."],
  ["JAX +3", "JAX defense (+2.5) vs a Bears offense without TE Loveland, RT Wright and CB Gordon questionable. Rain and 25-33 mph gusts keep it low-scoring, which helps the dog on a 3. Against: JAX missing TE Strange, RB Tuten, WR P. Washington, G Milum. All of that verified 1:52 PM PT."],
  ["WSH −3.5", "Titans lose LT Dan Moore Jr. and G Zavala; Cam Ward behind backups. WR Dike placed on IR Saturday. Against: Open-Meteo gusts to 37.8 mph and 0.7-1.4 mm/h rain; WeatherForecast has Heavy Rain at 1:00 PM CT. WSH CB Robertson out. All verified 1:52 PM PT."],
  ["DAL +7", "Correction 1:52 PM PT: Nwosu, DeMarcus Lawrence and Ernest Jones IV are Active, not questionable; DT Reed is Out. RT Lucas is now Out. Price is out for the year; Kupp still questionable after a Friday DNP. Gap still 3.0, line still SEA −7, so the lean is kept on the number. Against: DAL defense −4.9; Ferguson still questionable after a Friday DNP (Monday status unconfirmed). Recheck Monday."],
  ["Under 44.5 (GB at NO)", "Added Sun 8:05 AM PT after the total moved 43.5 to 44.5. Saints offense rated −3.1 with Rattler starting (Shough out) against a GB defense at +0.8; GB offense only +0.4. Indoors, so no weather help either way. Against: Packers get RB Josh Jacobs and WR Matthew Golden back (Pelissero, Schefter, Sun AM), and the −2.9 shade is a crude constant; games have run 1.0 over the close this season."],
  ["Under 53.5", "Highest total on the slate, indoors. Shaded 3.9 under. Penix not practicing Friday and an MRI being planned were verified. Jev sent the questionable-back tag and the Dalton-if-out comment to review, so those two inputs are unconfirmed. The lean does not require a Dalton start and is kept."],
];

const QBS: QBRow[] = [
  ["BUF", "Josh Allen", "Kyle Allen", "6.5", ""],
  ["JAX", "Trevor Lawrence", "Quinn Ewers", "6.0", ""],
  ["KC", "Patrick Mahomes", "Justin Fields", "5.5", ""],
  ["CIN", "Joe Burrow", "Joe Flacco", "5.5", "Burrow active, started Week 13 at CLE (ESPN injury feed)"],
  ["DET", "Jared Goff", "Joshua Dobbs", "5.5", ""],
  ["SF", "Brock Purdy", "Mac Jones", "5.0", "Active; started Week 13 at NYG (ESPN injury feed)"],
  ["CHI", "Caleb Williams", "Tyson Bagent", "4.5", "Questionable (right middle finger, mallet sprain); played without limitations Week 13 (ESPN injury feed)"],
  ["LAR", "Matthew Stafford", "Stetson Bennett IV", "4.5", "Questionable (right shoulder); sounds like he expects to play Week 14 vs SF (ESPN injury feed)"],
  ["DAL", "Dak Prescott", "Sam Howell", "4.5", ""],
  ["LAC", "Justin Herbert", "DJ Uiagalelei", "4.5", "Active; returned Week 13 at TB from a one-game concussion absence (ESPN injury feed)"],
  ["WSH", "Jayden Daniels", "Marcus Mariota", "4.0", "Questionable (left ankle); follow-up tests nothing concerning, expected to practice, should start Week 14 vs HOU if no setback (ESPN injury feed / Jhabvala, Mon Dec 7). Rated at Daniels"],
  ["SEA", "Sam Darnold", "Jalen Milroe", "3.5", "Lock on IR"],
  ["HOU", "C.J. Stroud", "Davis Mills", "3.5", ""],
  ["GB", "Jordan Love", "Tyrod Taylor", "3.5", ""],
  ["TB", "Baker Mayfield", "Jalon Daniels", "3.5", ""],
  ["NYJ", "Geno Smith", "Cade Klubnik", "3.5", ""],
  ["CAR", "Bryce Young", "Kenny Pickett", "3.0", ""],
  ["ATL", "Andy Dalton", "Not confirmed", "n/a", "Penix (throwing shoulder) ruled out for Week 14 at CLE; Dalton will start (ESPN injury feed, Mon Dec 7). Backup behind Dalton not confirmed. Penix minus Dalton was 2.5; ATL rating drops 2.5 for Dalton"],
  ["BAL", "Jacoby Brissett", "Joe Fagnano", "2.5", "Lamar Jackson on IR; Brissett filling in as starter (ESPN injury feed)"],
  ["DEN", "Bo Nix", "Jarrett Stidham", "2.0", ""],
  ["NYG", "J.J. McCarthy", "Jameis Winston", "2.0", "Winston questionable"],
  ["CLE", "Shedeur Sanders", "Dillon Gabriel", "1.5", "Watson on IR"],
  ["PIT", "Mason Rudolph", "Will Howard", "1.0", "Rodgers released Nov 25"],
  ["NO", "Spencer Rattler", "Zach Wilson", "1.0", "Shough out"],
  ["IND", "Anthony Richardson Sr.", "Riley Leonard", "1.0", "Jones released Nov 20"],
  ["LV", "Fernando Mendoza", "Aidan O'Connell", "1.0", ""],
  ["TEN", "Cam Ward", "Mitchell Trubisky", "1.0", ""],
  ["MIN", "Kirk Cousins", "Kyler Murray", "0.5", ""],
  ["NE", "Tommy DeVito", "Behren Morton", "0.0", "Maye out, est. Dec 27"],
  ["ARI", "Kedon Slovis", "Josh Johnson", "0.0", "QB1 Beck out Sun, back after bye"],
  ["MIA", "Kyle McCord", "Brady Cook", "0.0", "Willis on IR, to be designated for return this week; McCord in line to start if Willis is not cleared (ESPN injury feed, Mon Dec 7)"],
  ["PHI", "Joe Milton III", "Tanner McKee", "-1.0", "Hurts on IR"],
];

const PLAYERS: string[][] = [
  ["Myles Garrett", "LAR", "Edge", "1.5", "Questionable (hamstring)"],
  ["Micah Parsons", "GB", "Edge", "1.5", "Active (no designation for Week 13 vs NO)"],
  ["Danielle Hunter", "HOU", "Edge", "1.0", "Questionable (ESPN injury feed, Tue Dec 8)"],
  ["Nick Bosa", "SF", "Edge", "1.5", "Active"],
  ["T.J. Watt", "PIT", "Edge", "1.5", "Active"],
  ["Maxx Crosby", "LV", "Edge", "1.5", "Active"],
  ["Aidan Hutchinson", "DET", "Edge", "1.5", "Injured Reserve (season, torn ACL)"],
  ["Brian Burns", "NYG", "Edge", "1.0", "Injured Reserve (season, torn ACL)"],
  ["Rashawn Slater", "LAC", "LT", "1.0", "Injured Reserve (since Wk 4)"],
  ["Christian Darrisaw", "MIN", "LT", "1.0", "Questionable"],
  ["Trent Williams", "SF", "LT", "1.0", "Active"],
  ["Penei Sewell", "DET", "LT", "1.0", "Out (knee, believed MCL); likely out rest of regular season (ESPN injury feed, Mon Dec 7)"],
  ["Pat Surtain II", "DEN", "CB1", "1.0", "Active"],
  ["Sauce Gardner", "IND", "CB1", "0.8", "Active"],
  ["Jaycee Horn", "CAR", "CB1", "0.8", "Injured Reserve (quad, since late Sept)"],
  ["Quinyon Mitchell", "PHI", "CB1", "0.8", "Active"],
  ["Puka Nacua", "LAR", "WR1", "1.2", "Injured Reserve (season, MCL)"],
  ["Ja'Marr Chase", "CIN", "WR1", "1.2", "Active"],
  ["Justin Jefferson", "MIN", "WR1", "1.2", "Active"],
  ["CeeDee Lamb", "DAL", "WR1", "1.0", "Active"],
  ["Jaxon Smith-Njigba", "SEA", "WR1", "1.0", "Active"],
  ["Malik Nabers", "NYG", "WR1", "0.8", "Active; played Week 13 vs SF"],
  ["A.J. Brown", "NE", "WR1", "0.8", "Injured Reserve (hamstring)"],
  ["Terry McLaurin", "WSH", "WR1", "0.8", "Injured Reserve (season, knee surgery)"],
  ["Davante Adams", "LAR", "WR", "0.6", "Injured Reserve (hamstring); 21-day window not opened in Week 14 (McVay)"],
  ["Tee Higgins", "CIN", "WR", "0.6", "Questionable (hamstring); missed two straight, Taylor non-committal Monday"],
  ["DK Metcalf", "PIT", "WR1", "0.6", "Active; played Week 13 vs HOU"],
  ["Mike Evans", "SF", "WR1", "0.5", "Active; played Week 13 at NYG"],
];

const BACKTEST: string[][] = [
  ["Flat HFA (1.5, DEN 2.0)", "8.80", "76-68-4", "9.24", "94-81-5"],
  ["Fitted base only", "8.77", "81-63-4", "9.22", "101-74-5"],
  ["Base + factors", "8.78", "78-66-4", "9.24", "97-78-5"],
  ["Base + factors, capped ±1.5 (kept)", "8.78", "79-65-4", "9.24", "97-78-5"],
  ["Market closing line", "8.81", "", "", ""],
];

const FACTORS: string[][] = [
  ["Turf", "Same surface +1 visitor; opposite +1 home", "S"],
  ["Division / conference", "Same division +1 visitor; other conference +1 home", "S"],
  ["Prime time", "Home Thursday night +2, Sunday night +4, Monday night +2. Saturday night 0. Coming off Thursday night 0.", "S"],
  ["Off Monday night", "Was home, now home 0; was home, now away +4 opponent; was away, now home +6 opponent; was away, now away +8 opponent", "S"],
  ["Other schedule", "3rd away game in 4 +2 home. Off home OT +4 opponent; off away OT +2 opponent", "S"],
  ["Bye", "From current overall: below −2 is +4, +5 if away; −2 to +4 is +5, +6 if away; above +4 is +7, +8 if away", "S"],
  ["Travel", "2000+ miles +1 home. Visitor pairs as listed: TB/JAX/MIA, DAL/HOU, ATL/CAR, IND/CIN, CHI/GB, LV/LA +1; LAR/LAC, NYG/NYJ, BAL/WSH +2; other PHI/NYG/NYJ/WSH/NE/BAL/BUF combos +1", "S"],
  ["Time zones", "10:00 a.m. PT window: West +2, Mountain +1 to opponent. Night games, venue west of home zone: East +6, Central +3, Mountain +1 to opponent. 2nd straight trip 2+ zones +2 home", "S"],
  ["Bounce back / Super Bowl", "Lost last game by 19+ +2, by 29+ +4. Super Bowl winner first game +4 team, games 2-4 +2; loser first game +4 opponent, games 2-4 +2. Playoff bye +1 home.", "S"],
  ["E-factors", "2+ game losing streak +1 to that team (direction not stated; this is a guess). Playoff stakes +1 to the alive team when the other is mathematically out (none are, on this slate).", "E"],
  ["W-factors", "Warm visitor: 35F +0.25, 30F +0.50, 25F +0.75, 20F +1.00, 15F +1.25, 10F or below +1.75 home. Cold-dome visitor: 30-20F +0.25, 20-10F +0.50, 10-5F +0.75. Rain +0.25, hard rain +0.75 visitor. Decimals treated as points (heading is 0.20/W). Snow and wind for totals only.", "W"],
  ["QB W-factors", "0.15 pts each. Josh Allen +1 in heat or a dome, −1 in the cold (hot 80F+, cold 35F-; Caitlyn's cutoffs). Aaron Rodgers is the opposite, but he is not on a 2026 roster.", "QB W"],
];

function sg(x: number): string {
  if (Math.abs(x) < 0.05) return "0.0";
  return (x > 0 ? "+" : "") + x.toFixed(1);
}

export default function App() {
  const [view, setView] = useState<View>("Overall");
  const key = view === "Overall" ? "ovr" : view === "Offense" ? "off" : "def";
  const sorted = [...TEAMS].sort((a, b) => b[key] - a[key]);
  const rows = sorted.map((t) => [t.name, t.rec, (t.pd > 0 ? "+" : "") + t.pd, sg(t.ovr), sg(t.off), sg(t.def), t.qb]);
  const emphasisCol = view === "Overall" ? 3 : view === "Offense" ? 4 : 5;

  return (
    <Page
      title="NFL Power Ratings"
      width="wide"
      summary="Tuesday re-rate, Tue Dec 8, 9:26 AM PT: opponent-adjusted ratings for all 32 teams refit on 193 completed games through MNF Week 13 (SEA 36, DAL 10). Base home 0.575 (1.5 prior, 48 pseudo-games), situational cap ±3.0, walk-forward totals shade −0.37 through Week 13. ATL rated with Dalton (Penix out Week 14). Week 13 model leans confirmed: ATS 0-4, totals 1-1; Ian's own bets 3-0, tracked separately. No Week 14 leans logged here."
    >
      <Callout lead="Ian's edits are the source of truth.">
        Where Ian changes a rating, QB value or pick on this Page, his number replaces Caitlyn's. Ratings are points vs a league-average team on a neutral field; positive defense means fewer points allowed.
      </Callout>

      <Section heading="Team ratings">
        <Segmented<View> options={["Overall", "Offense", "Defense"]} value={view} onChange={setView} />
        <Table
          columns={["Team", "Record", "Pt diff", "Overall", "Off", "Def", "QB"]}
          rows={rows}
          emphasis={emphasisCol}
          align={["start", "end", "end", "end", "end", "end", "start"]}
        />
        <Text>Tuesday re-rate, Tue Dec 8, 9:26 AM PT: refit on 193 completed games (weeks 1-13 through MNF DAL@SEA). Records and point differential are from ESPN standings through Week 13. Falcons are rated with Andy Dalton (Penix ruled out for Week 14). Questionable QBs (Commanders Daniels, Rams Stafford, Bears Williams) are rated at QB1. Home edge is per game; see Method.</Text>
      </Section>

      <Section heading="Week 13 board">
        <Table
          columns={["Game", "Kickoff", "Rating line", "Situational", "Implied", "Market", "Gap toward", "Shaded total", "Total gap", "Market total", "Lean"]}
          rows={BOARD}
          emphasis={10}
          align={["start", "start", "end", "end", "end", "end", "end", "end", "end", "end", "start"]}
        />
        <Text>Monday card, Mon Dec 7 8:10 AM PT: DraftKings via ESPN shows SEA −6, total 51.5 (side was −7 Saturday). Our SEA −4.7 / 53.7 leaves a 1.3-point side gap toward DAL and +2.2 on the total, so it's a pass on both. DAL out: TE Ferguson, WR Mingo, DT Overton, WR Turpin (per X posts citing the final report; he isn't on ESPN's feed); G Booker questionable. SEA out: DT Reed, RT Lucas, G Bradford, RB Price. Kupp has no designation on ESPN's feed, and inactives come out about 90 minutes before kickoff. None of these players carry a value in the player table. NWS hourly (Open-Meteo hit its daily limit): 50F, south wind 10–14 mph, 22–29% chance of light rain, so no total adjustment. Jev verified all 12 inputs.</Text>
        <Text>Sunday refresh: DraftKings via ESPN odds feed read Sun Dec 6 at 8:01 AM PT. Moves since Saturday: DEN −16.5 to −17.5, GB −5.5 to −6, HOU −1.5 to −2.5; totals up a point in DET-ATL, GB-NO, SF-NYG, MIA-DEN, PHI-ARI and down a point in JAX-CHI, CIN-CLE, WSH-TEN. Open-Meteo forecasts re-read 8:02 AM PT: Nashville and Cleveland rain mostly gone (situational column adjusted), Chicago still wet at kickoff, Pittsburgh windy with gusts past 50 mph. Saturday note follows.</Text>
        <Text>Market lines are DraftKings via ESPN, first seen Sat Dec 5 at 1:06 PM PT, re-checked 1:08 PM PT and again at 1:52 PM PT; no line or total on this slate moved after 1:08 PM PT. The Thursday line is the DraftKings close. Moves since Fri: PHI −4.5 to −3.5, HOU −2.5 to −1.5, SEA −6.5 to −7; totals down a point in JAX-CHI, CIN-CLE, WSH-TEN, HOU-PIT. As of Sun Dec 6, 9:08 PM PT: the rating line uses base home of 0.50 (a 1.5 prior with 48 pseudo-games, refit on 192 completed games through Sunday; team ratings are still the Thursday fit). Situational is the net factor sum, capped at ±3.0, shown with the team it favors. Only the DAL at SEA row has been recomputed under these settings; Sunday games keep the numbers that were on the card. Shaded total = formula total minus the walk-forward shade from prior weeks only, currently −0.61, so the shaded total is the raw formula plus 0.61. The old 2.9 slate shade is retired. Lean bar: 3+ points on a side; 3+ on a shaded total, with weather overriding. DAL +7 was logged at SEA −4.0 (gap 3.0) and is unchanged; the new number is SEA −4.7, gap 2.3, which is below the bar. This Week 13 board is kept as the historical card; the Tuesday re-rate (base home 0.575, shade −0.37) is in the team table and Method.</Text>
        <Table
          columns={["Game", "Situational items", "Forecast"]}
          rows={ITEMS}
          align={["start", "start", "start"]}
        />
        <Text>Forecasts are Open-Meteo for the kickoff-to-+3h window, read Sat Dec 5 at 1:07 PM PT, cross-checked against the WeatherForecast hourly summary (rain in Chicago, Cleveland, Nashville and Pittsburgh; Nashville heavy rain at kickoff; light morning snow in Denver, about 33F at kickoff by that source). Rain and cold feed the situational column; wind and snow inform totals only.</Text>
      </Section>

      <Section heading="Key player values">
        <Table
          columns={["Team", "Starter", "Backup", "Value (pts)", "Status"]}
          rows={QBS}
          emphasis={3}
          align={["start", "start", "start", "end", "start"]}
        />
        <Text>QB value is the starter minus the named backup, in points of margin. All player values are Caitlyn's estimates.</Text>
        <Table
          columns={["Player", "Team", "Pos", "Value (pts)", "Status"]}
          rows={PLAYERS}
          emphasis={3}
          align={["start", "start", "start", "end", "start"]}
        />
        <Text>Season-ending absences (Nacua, Hutchinson, Burns, McLaurin, Slater) are already in the results, so use these values only for changes from here. Statuses refreshed from ESPN's injury feed, Tue Dec 8, 9:13 AM PT (Tuesday re-rate).</Text>
      </Section>

      <Section heading="Pick log">
        <Text>Tuesday re-rate check, Tue Dec 8, 9:26 AM PT: all six Week 13 model leans re-checked against ESPN finals and DraftKings closes (ESPN summary pickcenter); Jev verified all 14 Week 13 final scores and the 9 closing lines used. No grade changed. Model record, Week 13 and season: ATS 0-4-0, totals 1-1-0. Spread CLV +0.5 (DAL +7 vs close SEA −6.5; others 0), totals CLV +1.0 (DET-ATL Under 53.5 vs close 54.5). Ian's own bets 3-0, not in the model record.</Text>
        <Text>Model record after Monday night: ATS 0-4-0, totals 1-1-0. DAL +7 lost, SEA 36, DAL 10. Dallas lost 3 turnovers, and Seattle ran for 208 yards and 4 rushing touchdowns. Dallas scored 10 in the first quarter and nothing after. The close was SEA −6.5, so the logged +7 beat the close by half a point. Under the Dec 6 settings the Monday gap was 1.3, below the lean bar, but the Saturday lean is graded at the logged +7. Ian's own bets are tracked separately below and are not in the model record. Closing lines are DraftKings via the ESPN game summary, read Sun Dec 6 around 8 PM PT. Week 13 leans logged Sat Dec 5, 1:10 PM PT, before kickoff, and Jev-checked at 1:52 PM PT against a fresh ESPN injury feed, DraftKings-via-ESPN lines, Open-Meteo and WeatherForecast. Ian placed all five Week 13 leans at the logged lines (recorded Sat Dec 5, 2:04 PM PT; passes skipped). GB-NO Under 44.5 added Sun Dec 6, 8:05 AM PT, before kickoff; not marked placed. Leans only, no sizing. Jev probabilities are not pick confidence. The backtest shows no proven edge over the closing line.</Text>
        <Table
          columns={["Game", "Kickoff", "Lean", "Market when logged", "Our number", "Gap", "Result", "Jev check"]}
          rows={PICKS}
          emphasis={2}
          align={["start", "start", "start", "start", "end", "end", "start", "start"]}
        />
        <Table columns={["Lean", "Why"]} rows={REASONS} align={["start", "start"]} />

        <Text>Ian's own bets, tracked apart from the model record. Odds and stakes were not given, so they stay unknown. Added Sun Dec 6, about 8 PM PT.</Text>
        <Table columns={["Game", "Bet", "Result", "Our number", "Close (vs Ian's line)", "Odds / stake", "Vs the model"]} rows={OWN_BETS} align={["start", "start", "start", "start", "start", "start", "start"]} />

        <Text>Week 13 Sunday post-mortem. (a) is the model being structurally off, (b) is something specific to the game that we missed or could not know, (c) is variance. Box scores are from ESPN game summaries; the Daniels details also come from public X posts.</Text>
        <Table columns={["Lean", "Main cause", "What the box score says", "Closing line"]} rows={POSTMORTEM} align={["start", "start", "start", "start"]} />

        <Text>Pass review: every Sunday game we passed on, graded at the 8 AM PT card line. Direction means the side our number favored. Sides went 3-8 across the 11 games with a side, counting the leans, and the 3+ bucket went 0-4. Totals went 3-9. This is 12 games, so it is noise, not evidence.</Text>
        <Table columns={["Game", "Our number", "Card line", "Gap", "Direction", "Final", "Result"]} rows={PASSES} align={["start", "end", "end", "end", "start", "start", "start"]} />
        <Table columns={["Gap", "Sides (leans included)", "Totals (leans included)"]} rows={PASS_BUCKETS} align={["start", "start", "start"]} />
        <Text>No pass would have been a good play on a gap of 2.5 or more. The only winning direction at 3+ was a total we had passed for weather (WSH–TEN Over 45.5 vs 41.5, final 47). CIN and BUF are the home-edge games: with a 1.5 home edge our gap shrinks to 1.8 and 1.5, which is below the lean bar and still the wrong side. Over 12 games the home teams beat the market by about 6.8 on average and our number by about 8.1, so most of that miss is shared with the market and the extra 1.3 is inside noise. Our margin error was 10.1 points a game vs 8.6 for the card line and 8.7 for the close. Totals averaged 45.1 against a 42.75 close; the raw formula averaged 45.6, so the −2.9 shade turned a roughly right formula into a miss and the Unders went 1-5.</Text>
        <Text>For the Tuesday re-rate to consider: check Daniels' Monday scans before refitting WSH and TEN; refit team ratings (unchanged tonight) and refresh base home and the walk-forward shade once Week 13 is in; upgrade DEN, CLE and discount CHI for the JAX turnovers; Dalton played for ATL. The 2.9 totals shade, unshrunk base of −0.18, and ±1.5 cap were already replaced Sun Dec 6, 9:08 PM PT.</Text>
      </Section>

      <Section heading="Method">
        <Text>Ridge fit on 193 games (weeks 1-13, through MNF DAL@SEA; Tuesday re-rate Tue Dec 8, 9:26 AM PT; previously the Thursday Dec 3 fit on 180 games): each team's points equal the league mean plus its offense minus the opponent's defense plus half the game's home edge. Each game's QB effect is removed first, and the current starter is added back to offense. Margins are capped at 24. Prior: DraftKings preseason win totals at 2.1 points per win, worth about 35% of a team's rating.</Text>
        <Text>Base home: the flat 1.5-point HFA was retired Dec 4, and the unshrunk fitted value of −0.18 was retired Dec 6. Base home is now fitted with a 1.5-point prior and 48 pseudo-games. Tuesday re-rate Tue Dec 8, 9:26 AM PT, on all 193 completed games through Week 13 (incl. MNF): base home 0.575, and team ratings refit in the same pass. (Sun Dec 6, 9:08 PM PT fit on 192 games through Sunday: 0.50.) Neutral-site games get no base home. Each game's situational sum from the book's tables is added on top, capped at ±3.0 points (raised from ±1.5 the same day).</Text>
        <Equation>{"home edge = base_home + capped situational sum"}</Equation>
        <Equation>{"spread (home) = overall_home − overall_away + home edge + availability"}</Equation>
        <Equation>{"total = 2 × 23.02 + off_home − def_away + off_away − def_home"}</Equation>
        <Table columns={["Factor", "Rule as implemented", "Unit"]} rows={FACTORS} align={["start", "start", "start"]} />
        <Text>S and E factors are 0.20 points each; QB W-factors are 0.15. The W-list cold and rain decimals are treated as points; the heading is 0.20/W, so the unit is ambiguous. These are the book's 2022-23 values, matched to Ian's reading of pages 12-15. Not implemented: matchup situations (variable), snow and heavy wind (recorded for totals only), and the subjective E-factors (coaching and player moves, game importance, results history). Night-game time-zone penalties are applied only when the venue is west of the team's home zone, so they do not cancel a home Sunday or Monday night bonus in the East.</Text>
        <Table
          columns={["Model", "MAE rolling", "ATS rolling", "MAE leave-week-out", "ATS leave-week-out"]}
          rows={BACKTEST}
          emphasis={1}
          align={["start", "end", "end", "end", "end"]}
        />
        <Text>Rolling means fitting on earlier weeks and predicting the next week (148 games, weeks 3-13). ATS is against the DraftKings closing line. All versions use the QBs who actually played, so they have hindsight the market did not. After the book-accurate patch, capped factors are 0.015 MAE worse than base-only on the rolling test (was 0.004); still well inside noise. The factors neither help nor hurt yet. This Dec 4 backtest used a fitted base of −0.18 and a ±1.5 cap. Bye tiers used current overall ratings, a mild leak on the 24 bye applications.</Text>
        <Text>Dec 6 walk-forward, weeks 3–13, 160 games including Sunday finals, vs the DraftKings close. Market margin miss 8.80, ours 8.87. No spread change (home prior, cap 3.0, heavier situational weights) beat that by more than noise. The 2.9 totals shade was the one significant miss: unders at a 3-point gap went 27-48 (p=0.02). Adopted: home prior 1.5 with 48 pseudo-games, cap ±3.0, and a walk-forward totals shade from prior weeks only (Tuesday re-rate: −0.37 through Week 13; was −0.61 through Week 12). Heavier bounce-back and road-fatigue weights were not adopted.</Text>
        <Text>Availability is a QB swap (starter value minus replacement value) plus any non-QB value from the table above. The total is crude and ignores pace. Sources: ESPN scoreboard, box scores, game pages and injury feed; RotoWire (DraftKings win totals); Open-Meteo archive and forecast; rbsdm, SumerSports and Pigskin Nightly EPA tables as cross-checks.</Text>
      </Section>
    </Page>
  );
}
