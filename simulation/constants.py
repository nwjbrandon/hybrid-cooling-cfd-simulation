"""Physical constants and design targets shared by the estimate and the CFD case."""

AIR_DENSITY_KG_M3 = 1.2
AIR_CP_J_KG_K = 1006.0
AIR_KINEMATIC_VISCOSITY_M2_S = 1.5e-5
AIR_EXPANSION_1_K = 3.4e-3
AIR_PRANDTL = 0.71
TURBULENT_PRANDTL = 0.85
GRAVITY_M_S2 = 9.81

# Inside surface heat transfer coefficient (convection + radiation), ISO 6946.
INSIDE_SURFACE_W_M2K = 7.7

TARGET_ROOM_C = 26.0
STILL_AIR_M_S = 0.1
TYPICAL_FAN_ZONE_M_S = 0.8
SLICE_HEIGHTS_M = (0.6, 1.2, 1.8, 2.5)
OCCUPIED_ZONE_M = (0.1, 1.8)
