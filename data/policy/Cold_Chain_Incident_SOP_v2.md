# Cold-Chain Incident SOP - Southern California Logistics Operations

- Document ID: SOP-CC-INC
- Version: 2.4
- Effective date: 01 January 2021
- Classification: Internal operations only
- Owner: Logistics Control Tower

> This SOP defines temperature-control requirements, breach response procedures, route-congestion actions, risk escalation thresholds, and incident documentation.

## 1. Temperature Control and Spoilage Prevention

### 1.1 Temperature bands
All refrigerated (reefer) fleets must be monitored with IoT temperature sensors (Current_Temperature_C, legacy field IOT_TEMP_VAL_C).
- Fresh perishables (produce, dairy, meat): 0 C to 4 C.
- Pharmaceuticals and vaccines: 2 C to 8 C.
- Frozen goods: -25 C to -15 C.
Readings inside the band are compliant. Readings outside the band are a temperature breach.

### 1.2 Critical Breach Protocol
A critical breach is when Current_Temperature_C is above 4.0 C for fresh perishables (or outside the band for the cargo type).
1. The dispatcher must immediately contact the driver and instruct them to start the auxiliary cooling unit.
2. Check ETA_Variation_Hours for the vehicle.
3. If the ETA delay is greater than 1 hour, divert the vehicle to the nearest emergency cold storage facility.
4. If the ETA delay is 1 hour or less, continue to destination and re-check the temperature every 15 minutes.
5. Log the breach, the action taken and the time in the incident log.

### 1.3 Over-cooling
If Current_Temperature_C is below 0 C for fresh perishables, the driver must reduce cooling. Repeated over-cooling
on the same route for more than 2 hours is a Tier 1 incident.

### 1.4 External heat
When live outside temperature on the corridor is above 35 C, dispatchers should pre-cool reefers by 1 C and
increase temperature checks to every 15 minutes.

## 2. Route Congestion and Diversion Tactics

### 2.1 Port congestion
Port congestion heavily impacts SLA compliance (Port of Long Beach / LA). If Port_Congestion_Level (legacy PRT_CNG_LVL) exceeds a severity index of 7.0, standard routing is suspended:
1. Do not hold freight at the port.
2. Divert all active shipments to the Inland Empire Overflow Depot (San Bernardino) for cross-docking.
3. Notify the customer service team of a possible SLA impact.

### 2.2 Traffic congestion
If Traffic_Congestion_Level is greater than 8 and ETA_Variation_Hours is greater than 2, the dispatcher should
re-route the vehicle using the alternate corridor and update the customer ETA.

### 2.3 Severe weather
If Weather_Condition_Severity is greater than 0.8 (or live weather shows heavy rain, strong wind above 50 km/h,
or extreme heat), reduce speed limits for the route and consider a delayed departure.

## 3. Risk Classification Trigger

Any shipment with Risk_Classification = 'High Risk' (legacy RISK_CLS_TXT) combined with Delay_Probability
(legacy DELAY_PROB_DEC) greater than 0.65 must be escalated to the Tier 2 Logistics Manager within 30 minutes.

## 4. Escalation Tiers

### 4.1 Tier 1 - Dispatcher level
Owner: shift dispatcher. Use when the dispatcher can fix the issue on their own authority.
Examples: contacting the driver, starting auxiliary cooling, minor re-routing, ETA updates, over-cooling corrections.
Response time: immediate (within 15 minutes).

### 4.2 Tier 2 - Logistics Manager
Owner: on-call Logistics Manager. Use when the issue needs management approval or affects the customer.
Triggers: High Risk shipment with delay probability above 0.65, a temperature breach with ETA delay above 1 hour
(diversion to emergency cold storage), port congestion above 7, or any expected SLA breach.
Response time: within 30 minutes.

### 4.3 Tier 3 - Operations Director
Owner: Operations Director. Use for cargo loss, safety incidents, or a Tier 2 issue unresolved after 2 hours.

### 4.4 Rule of thumb
If you can fix it by calling the driver and re-routing on your own authority, it is Tier 1.
If a high-risk shipment is likely to be delayed or breached, it is Tier 2.

## 5. Documentation
Every incident must record: time (UTC), coordinates, readings, tier, action taken and the person notified.
