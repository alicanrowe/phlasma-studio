"""What the Y'2 rider's coat measures: the retailer's size chart and landmarks read off the retailer's front photo.

Photo scale. The coat hangs 845 px from the back neck seam to the lowest hem point in our 1763 x 1125 comparison image, and
the chart length for size 40 is 850 mm measured from the back neck seam, so 1.006 mm per px. Check: the shoulder width
reads 435 px = 437 mm against 440 mm on the chart. (Taking 850 mm from the TOP of the collar, as the earlier shape check
did, makes everything 8% too small and misses the shoulder width by 35 mm.)

Photo frame: u = mm from centre front, positive towards the wearer's LEFT (viewer's right); d = mm below the back neck seam.
Each point is read by eye, about +-4 mm, off a coat that bulges on a hanger, so lengths across the body read short.
"""
CHART_40 = dict(length=850.0, shoulder=440.0, chest=550.0, sleeve=600.0)   # mm, retailer size chart; chest is flat width

MM_PER_PX = 1.006
READ_ERR = 4.0

PHOTO = dict(
    # collar: one leaf with a long point, snapped down
    collar_back_height=(65.0, 75.0),        # visible at centre back
    collar_tip_R=(-165.0, 90.0), collar_tip_L=(145.0, 106.0),
    collar_front_edge=123.0,                # leaf edge from the roll to the point, nearly level
    collar_outer_edge_visible=131.0,
    # lapels: cut in one with the fronts, folded back on the roll line, snap at each point
    gorge_R=(-42.0, 85.0), gorge_L=(39.0, 85.0), v_bottom=(-11.0, 194.0),
    lapel_tip_R=(-122.0, 137.0), lapel_tip_L=(106.0, 142.0),
    lapel_top_edge=92.0, lapel_edge_L=187.0,
    break_L=(-46.0, 272.0),                 # zip slider, top of the closed front
    # closure: the wearer's LEFT front lies over the right; its edge carries half the main zip, up the lapel edge to the point
    main_zip_u=-39.0, main_zip_bottom_d=672.0, left_edge_u=-30.0,
    right_zip_top=(-98.0, 90.0), right_zip_break=(-46.0, 272.0),   # other half, set in on the right front; 189 mm = lapel_edge_L
    # left chest
    chest_slant_zip=((46.0, 222.0), (157.0, 194.0)),
    d_panel=((-11.0, 259.0), (-11.0, 450.0), (17.0, 500.0), (131.0, 516.0), (204.0, 412.0), (145.0, 301.0), (50.0, 259.0)),
    d_zip=((22.0, 278.0), (22.0, 448.0)),
    flap=dict(u=(45.0, 157.0), top=334.0, side=384.0, point=(102.0, 396.0), snap=(98.0, 378.0)),
    patch=dict(u=(51.0, 150.0), bottom=476.0),
    # hand pockets
    side_zip_R=((-120.0, 320.0), (-172.0, 490.0)),
    welt_R=((-143.0, 542.0), (-195.0, 682.0)), welt_L=((126.0, 550.0), (195.0, 689.0)), welt_width=17.0,
    # hem: lowest by the front edge, 28 mm higher at the side, front corners rounded
    hem_front_d=850.0, hem_side_d=822.0, hem_corner=(28.0, 65.0),
)


def to_job(u, d, side="L", cf=570.0, cb_neck_y=-8.7):
    """Photo point -> drape-job frame, drawn as a LEFT part (x >= 0). `side` is the front it lies on."""
    return (cf - u if side == "L" else cf + u, cb_neck_y - d)
