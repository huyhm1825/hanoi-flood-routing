from pyproj import CRS,Transformer
from shapely import transform
from shapely.geometry import LineString,Polygon,box,mapping


def controlled_cases(protocol):
    lon,lat=protocol['controlled']['center_lon_lat']
    to_geo=Transformer.from_crs(CRS.from_proj4(f'+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m'),'EPSG:4326',always_xy=True).transform
    def geo(g):return mapping(transform(g,to_geo,interleaved=False))
    start=list(to_geo(-500,0));end=list(to_geo(500,0))
    def route(name,y,eta,first=-500):
        coords=[(first,0),(first,y),(500,y),(500,0)] if y else [(first,0),(0,0),(500,0)]
        return {'id':name,'geometry':geo(LineString(coords)),'duration_s':eta}
    def zone(name,x1,x2,y1,y2,depth=15,warn=10,danger=20):
        return {'type':'Feature','geometry':geo(box(x1,y1,x2,y2)),
                'properties':{'station_id':name,'name':name,'source':'demo','water_depth_cm':depth,'warning_threshold_cm':warn,'danger_threshold_cm':danger}}
    deep=zone('deep',-45,45,-85,-75,19)
    shallow=zone('shallow',-55,55,75,85,11)
    near=zone('near',-100,100,-20,-11)
    cases={
        'depth_tradeoff':([route('deep_fast',-80,300),route('shallow',80,325)],[deep,shallow],[]),
        'cap_small_gain':([route('fast',-80,300),route('small_gain',80,600)],[zone('fast-zone',-50.5,50.5,-85,-75),zone('slow-zone',-50,50,75,85)],[]),
        'dry_clearance':([route('near',0,300),route('far',69,322)],[near],[]),
        'overlap':([route('through',0,300),route('around',100,340)],[zone('a',-100,50,-5,5,11),zone('b',-50,100,-5,5,19)],[]),
        'connector':([route('connector',0,300,-450),route('around',100,330)],[zone('access',-490,-460,-5,5,19)],[]),
        'tiny_intersection':([route('tiny',0,300),route('dry',100,340)],[zone('tiny-zone',-0.01,0.01,-5,5,11)],[]),
        'boundary_contact':([route('touch',0,300),route('dry',100,340)],[{'type':'Feature','geometry':geo(Polygon([(0,0),(-10,-10),(10,-10),(0,0)])),'properties':near['properties']}],[]),
        'no_warning':([route('fast',0,300),route('slow',100,340)],[],[]),
        'all_blocked':([route('a',0,300),route('b',100,340)],[],[geo(box(-10,-200,10,200))]),
        'red_detour':([route('red',0,300),route('valid',100,900),route('farther',180,950)],[zone('near-valid',-100,100,75,89)],[geo(box(-20,-10,20,10))]),
        'different_thresholds':([route('absolute_deeper',-80,300),route('relative_higher',80,325)],[zone('25cm',-50,50,-85,-75,25,20,40),zone('19cm',-50,50,75,85,19,10,20)],[]),
        'budget_boundary':([route('wet',0,300),route('dry_at_cap',100,420),route('dry_over_cap',150,420.001)],[zone('wet-zone',-100,100,-5,5,19)],[]),
    }
    assert set(cases)==set(protocol['controlled']['scenarios'])
    for name in protocol['controlled']['scenarios']:
        trips,zones,red=cases[name]
        for vehicle in protocol['controlled']['vehicles']:
            yield {'case_id':f'CONTROL_{name}_{vehicle}','cohort':'controlled','scenario':name,'vehicle':vehicle,'start':start,'end':end,
                   'candidates':trips,'warning_features':zones,'red_geometries':red,'eligible':True,'exclusion_reason':None,
                   'baseline_amber_affected':None,'baseline_red_affected':None,'source':'synthetic geometry and ETA'}
