import pygame, random, math, sys
pygame.init()

# Constants
WIDTH, HEIGHT = 1200, 800
WORLD_W, WORLD_H = 2400, 1600
VIEW_W, VIEW_H = int(WIDTH*0.8), int(HEIGHT*0.85)
HUD_H = HEIGHT - VIEW_H
FPS = 60
NUM_PARTICLES = 1200
SWITCHES = 12
SW_W, SW_H = 60, 40
LED_BLINK_PERIOD = 0.3

# Colors
BLACK = (5,5,15)
DARK = (20,20,40)
GRAY = (100,100,120)
BLUE = (50,100,200)
YELLOW = (255,255,150)
RED = (255,100,100)
GREEN = (100,255,100)
ORANGE = (255,150,50)
CYAN = (100,255,255)
WHITE = (255,255,255)

# Particle types: 0=rock(heavy attract),1=gas(float repel),2=light(orbit),3=energy(explosive),4=biomass(grow),5=metal(dense),6=fuel(volatile),7=drone(smart)
TYPES = 8
PARTICLE_COLORS = [GRAY, BLUE, YELLOW, RED, GREEN, (200,200,200), ORANGE, CYAN]
PARTICLE_MASS = [10, 0.5, 0.1, 1, 2, 15, 3, 5]  # affects collision

# Fixed force matrix [from][to]: attract positive, repel negative
FORCE_MATRIX = [
    [0, 0.1, -0.05, 0.2, 0.3, 0.4, 0, 0],   # rock
    [-0.1, 0, 0.1, -0.1, 0.5, 0, 0.1, 0],    # gas
    [0.05, -0.1, 0, 1.5, 0, 0, 0, 0],         # light
    [-0.2, 0.1, -1.5, 0, -0.3, -0.5, 2, 0],   # energy
    [-0.3, -0.5, 0, 0.3, 0, 0, 0.5, 0],       # biomass
    [-0.4, 0, 0, 0.5, 0, 0, -0.2, 0.3],       # metal
    [0, -0.1, 0, -2, -0.5, 0.2, 0, 1],        # fuel
    [0, 0, 0, 0, 0, -0.3, -1, 0]              # drone
]

# Archetypes: hidden! Each has switch_effects (12 funcs), update_state func, gauges (3 funcs 0-1), win_cond func
ARCHETYPES = [
    {  # 0: Ore Miner - collect rock->metal->fuel->replicate
        'name': 'ORE HARVESTER',
        'switch_effects': [
            lambda: emit_particles(5, 10, dir=0),  # drill right
            lambda: emit_particles(5, 10, dir=1),
            lambda: emit_particles(7, 5, dir=0),   # drone
            lambda: emit_particles(7, 5, dir=1),
            None, None, None, None,
            lambda: convert_near_core(0,5, rate=0.1),  # rock->metal
            lambda: convert_near_core(5,6, rate=0.05), # metal->fuel
            lambda: [], [], [], []  # replicate trigger
        ],
        'update_state': lambda s,dt,p: update_miner(s,dt,p),
        'gauges': [
            lambda s: min(1, s['energy']/200),
            lambda s: min(1, s['mass']/1500),
            lambda s: min(1, s['progress']/1),
            lambda s: 0.0   # dummy arc gauge (or make it meaningful later, e.g. s.get('something', 0)/max_value)
        ],
        'win': lambda s: s['progress'] >=1 and len([p for p in p if p['type']==4 and dist(p,core)<100]) >=2  # 2nd core-like biomass?
    },
    {  # 1: Photobiotic Algae - light+gas -> biomass ring sustain
        'name': 'PHOTOBIOTIC',
        'switch_effects': [
            lambda: field_emit(1,20, strength=0.2),  # gas field
            lambda: field_emit(2,15, strength=0.3),  # light attract
            lambda: emit_particles(4,30),             # seed biomass
            None, None,
            lambda: convert_near_core(1,4,0.15),     # gas->biomass
            lambda: convert_near_core(2,4,0.2),      # light->biomass
            None,None,None,None,None,None
        ],
        'update_state': lambda s,dt,p: update_algae(s,dt,p),
        'gauges': [lambda s: min(1,s['energy']/150), lambda s: min(1,s['biomass']/800), lambda s: min(1,s['ring_stable']/30)],
        'win': lambda s: s['ring_stable'] >=30
    },
    {  # 2: Solar Vanguard - light harvest -> sails -> escape
        'name': 'SOLAR VANGUARD',
        'switch_effects': [None]*4 + 
            [lambda: emit_particles(2,50, vel=3)]*2 +  # light burst
            [lambda: field_emit(2,100,1.0)] + [None]*5,
        'update_state': lambda s,dt,p: update_solar(s,dt,p),
        'gauges': [lambda s: min(1,s['charge']/500), lambda s: min(1,s['sails']/10), lambda s: min(1,s['velocity']/20)],
        'win': lambda s: s['velocity'] >20 and s['charge']>400
    },
    {  # 3: Fusion Spark - gas compress -> energy -> nova rebuild
        'name': 'FUSION SPARK',
        'switch_effects': [
            lambda: field_emit(1,50,-0.8),  # compress gas
            lambda: emit_particles(3,20),
            lambda: convert_near_core(1,3,0.25),
            None]*3 + [None]*8,
        'update_state': lambda s,dt,p: update_fusion(s,dt,p),
        'gauges': [lambda s: min(1,s['energy']/300), lambda s: min(1,s['compression']/1), lambda s: min(1,s['nova_ready']/1)],
        'win': lambda s: s['nova_ready'] >=1
    }
]

particles = []
switches = [False] * SWITCHES
probe_state = {}
current_archetype = 0
cam_x, cam_y = WORLD_W//2, WORLD_H//2
core_x, core_y = WORLD_W//2, WORLD_H//2
time = 0
font = pygame.font.SysFont('monospace', 16)
bigfont = pygame.font.SysFont('monospace', 24)
win_reveal = None
game_won = False

screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("NULL PROBE")
clock = pygame.time.Clock()

def dist(p1, p2):
    return math.hypot(p1[0]-p2[0], p1[1]-p2[1])

def init_game():
    global particles, switches, probe_state, current_archetype, cam_x, cam_y, core_x, core_y, time, game_won, win_reveal
    particles = []
    switches = [False] * SWITCHES
    current_archetype = random.randint(0,3)
    probe_state = {
    'energy': 50 + random.randint(-20,20),
    'mass': 0,
    'progress': 0,
    'biomass': 0,          # for algae
    'ring_stable': 0,      # for algae
    'charge': 0,           # for solar
    'sails': 0,            # for solar
    'velocity': 0,         # for solar
    'compression': 0,      # for fusion
    'nova_ready': 0,       # for fusion
}  # archetype specific keys added in update
    cam_x = core_x = WORLD_W // 2
    cam_y = core_y = WORLD_H // 2
    time = 0
    game_won = False
    win_reveal = None
    # Spawn initial debris
    for _ in range(NUM_PARTICLES):
        angle = random.uniform(0, math.tau)
        r = random.uniform(200, 800)
        px = core_x + math.cos(angle) * r
        py = core_y + math.sin(angle) * r
        particles.append({'x':px, 'y':py, 'vx':random.uniform(-2,2), 'vy':random.uniform(-2,2),
                          'type':random.choices(range(4), weights=[40,20,20,20])[0], 'size':1+random.random()*4})

def emit_particles(ptype, count=10, dir=0, vel=2):
    for _ in range(count):
        angle = random.uniform(dir-math.pi/4, dir+math.pi/4)
        px = core_x + math.cos(angle)*20
        py = core_y + math.sin(angle)*20
        vx = math.cos(angle)*vel + random.uniform(-0.5,0.5)
        vy = math.sin(angle)*vel + random.uniform(-0.5,0.5)
        particles.append({'x':px,'y':py,'vx':vx,'vy':vy,'type':ptype,'size':1.5+random.random()*2})

def field_emit(ptype, count, strength):
    # Simple: emit + temp force boost next frame (global for sim)
    pass  # Expand if needed

def convert_near_core(from_type, to_type, rate):
    global probe_state
    converts = 0
    for p in particles[:]:
        if dist((p['x'],p['y']), (core_x,core_y)) < 80 and p['type'] == from_type:
            if random.random() < rate:
                p['type'] = to_type
                p['vx'] *= 0.5
                p['vy'] *= 0.5
                converts += 1
    probe_state['energy'] += converts * 0.5  # side effect

# Archetype updates (called every frame if switches suggest)
def update_miner(s, dt, p):
    # Collect rock mass
    rock_near = sum(1 for pp in p if dist((pp['x'],pp['y']),(core_x,core_y))<100 and pp['type']==0)
    s['mass'] += rock_near * dt * 0.1
    s['progress'] = min(1, s['mass']/1000)
    s['energy'] += dt * 2  # passive
    s['energy'] = min(300, s['energy'])

def update_algae(s, dt, p):
    biomass = sum(1 for pp in p if pp['type']==4)
    s['biomass'] = biomass
    # Ring stable if biomass circling
    ring_score = sum(1 for pp in p if pp['type']==4 and 150<dist((pp['x'],pp['y']),(core_x,core_y))<250 and abs(pp['vx'])+abs(pp['vy'])>1)
    s['ring_stable'] += (ring_score > 20) * dt
    s['energy'] += biomass * dt * 0.05

def update_solar(s, dt, p):
    light_harvest = sum(1 for pp in p if pp['type']==2 and dist((pp['x'],pp['y']),(core_x,core_y))<150)
    s['charge'] += light_harvest * dt * 0.3
    s['sails'] = sum(1 for sw in switches[4:6] if sw)
    core_vx = sum(p['vx'] for p in p if p['type']==2)/max(1,len(p))
    s['velocity'] = abs(core_vx) + abs(sum(p['vy'] for p in p if p['type']==2)/max(1,len(p)))

def update_fusion(s, dt, p):
    gas_near = sum(1 for pp in p if dist((pp['x'],pp['y']),(core_x,core_y))<60 and pp['type']==1)
    s['compression'] += gas_near * dt * 0.02
    s['energy'] += s['compression'] * dt * 0.1
    if s['energy'] > 250:
        s['nova_ready'] += dt
        # mini explosion
        for pp in p:
            d = dist((pp['x'],pp['y']),(core_x,core_y))
            if d < 200:
                pp['vx'] += (pp['x']-core_x)/d * 10
                pp['vy'] += (pp['y']-core_y)/d * 10

screen.fill(BLACK)
pygame.display.flip()
init_game()

running = True
while running:
    dt = clock.tick(FPS) / 1000.0
    time += dt

    for event in pygame.event.get():
        if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
            running = False
        if event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE:
            init_game()
        if event.type == pygame.MOUSEBUTTONDOWN and not game_won:
            mx, my = event.pos
            if VIEW_W < mx < WIDTH and VIEW_H < my < HEIGHT:  # HUD clicks
                switch_idx = (mx - VIEW_W) // (SW_W + 10) % SWITCHES  # rough grid
                switches[switch_idx] = not switches[switch_idx]

    if not game_won:
        # Update particles
        for i in range(len(particles)):
            p = particles[i]
            fx, fy = 0, 0
            px, py = p['x'], p['y']
            # Sample forces (optimize: every 4th particle full calc)
            sample_start = i % 4
            for j in range(sample_start, len(particles), 4):
                q = particles[j]
                dx = q['x'] - px
                dy = q['y'] - py
                d = math.hypot(dx, dy)
                if 0 < d < 150:
                    f = FORCE_MATRIX[p['type']][q['type']] * PARTICLE_MASS[q['type']] / (d * d + 1)
                    fx += f * dx / d
                    fy += f * dy / d
            # Core attract
            dx = core_x - px
            dy = core_y - py
            d = math.hypot(dx, dy)
            if d > 0:
                f = 300 / (d * d + 100)
                fx += f * dx / d * (1 + 0.1 * PARTICLE_MASS[p['type']])
                fy += f * dy / d
            p['vx'] += (fx / max(1, PARTICLE_MASS[p['type']])) * dt
            p['vy'] += (fy / max(1, PARTICLE_MASS[p['type']])) * dt
            p['vx'] *= 0.97
            p['vy'] *= 0.97
            p['x'] += p['vx'] * dt * 60
            p['y'] += p['vy'] * dt * 60
            # Bounce world edges
            if p['x'] < 50 or p['x'] > WORLD_W-50: p['vx'] *= -0.6
            if p['y'] < 50 or p['y'] > WORLD_H-50: p['vy'] *= -0.6

        # Switch effects
        active_sw = [i for i,s in enumerate(switches) if s]
        for i in active_sw:
            if ARCHETYPES[current_archetype]['switch_effects'][i]:
                ARCHETYPES[current_archetype]['switch_effects'][i]()

        # Archetype state update
        ARCHETYPES[current_archetype]['update_state'](probe_state, dt, particles)

        # Check win
        if ARCHETYPES[current_archetype]['win'](probe_state):
            game_won = True
            win_reveal = ARCHETYPES[current_archetype]

        # Cam follow core (slight drift if moving)
        cam_x += (core_x - cam_x) * 0.05
        cam_y += (core_y - cam_y) * 0.05

    # Draw
    screen.fill(BLACK)

    # Viewport
    view_rect = pygame.Rect(0, 0, VIEW_W, VIEW_H)
    pygame.draw.rect(screen, DARK, view_rect)
    pygame.draw.rect(screen, (30,30,60), view_rect, 3)

    # Particles (trail fade via alpha? simple overdraw)
    for p in particles:
        col = PARTICLE_COLORS[p['type']]
        alpha = max(50, 255 - dist((p['x'],p['y']),(cam_x,cam_y))*0.3)
        # glow
        s = int(p['size']*2)
        pygame.draw.circle(screen, (*col, min(100,alpha//3)), (int(p['x']-cam_x),int(p['y']-cam_y)), s)
        pygame.draw.circle(screen, (*col, min(255,alpha)), (int(p['x']-cam_x),int(p['y']-cam_y)), int(p['size']))

    # Core
    core_dist = math.sin(time*5)*5
    pygame.draw.circle(screen, CYAN, (int(VIEW_W//2 + core_dist), int(VIEW_H//2)), 25, 4)
    pygame.draw.circle(screen, (0,200,255), (int(VIEW_W//2), int(VIEW_H//2)), 12)

    # HUD Panel
    hud_y = VIEW_H
    pygame.draw.rect(screen, DARK, (0, hud_y, WIDTH, HUD_H))
    pygame.draw.rect(screen, GRAY, (0, hud_y, WIDTH, HUD_H), 2)

    # Switches grid
    for i in range(SWITCHES):
        x = VIEW_W + 20 + (i % 6) * (SW_W + 15)
        y = hud_y + 20 + (i // 6) * (SW_H + 20)
        col = ORANGE if switches[i] else DARK
        pygame.draw.rect(screen, col, (x, y, SW_W, SW_H), 0)
        pygame.draw.rect(screen, WHITE, (x, y, SW_W, SW_H), 2)
        # Label? No - mystery
        # Blink LED
        blink = (time % LED_BLINK_PERIOD) < (LED_BLINK_PERIOD * 0.6)
        led_col = GREEN if blink and switches[i] else RED
        pygame.draw.circle(screen, led_col, (x+SW_W+8, y+SW_H//2), 6)

    # Gauges (3 vertical bars + 1 arc)
    gauge_funcs = ARCHETYPES[current_archetype]['gauges']
    gauge_vals = [func(probe_state) for func in gauge_funcs]
    for i, val in enumerate(gauge_vals[:3]):
        x = VIEW_W + 50 + i*80
        y = hud_y + 20
        h = int(200 * val)
        pygame.draw.rect(screen, DARK, (x-5, y+200-h, 10, h+5))
        pygame.draw.rect(screen, (int(100+155*val), int(100+155*(1-val)), 0), (x-3, y+200-h, 6, h), 0)
        pygame.draw.rect(screen, WHITE, (x-5, y+200-h, 10, h+5), 2)

    # Arc gauge (only if we have at least 4 values)
    if len(gauge_vals) >= 4:
        arc_value = gauge_vals[3]
    else:
        arc_value = 0.0   # or min(1, probe_state.get('energy',0)/300) as fallback

    cx = WIDTH - 100
    cy = hud_y + HUD_H - 60
    radius = 35
    start_angle = -math.pi/2
    end_angle = start_angle + arc_value * math.tau * 0.8

    points = []
    for a in range(20):
        ang = start_angle + (a / 19.0) * (end_angle - start_angle)
        points.append((cx + math.cos(ang)*radius, cy + math.sin(ang)*radius))

    if points:
        pygame.draw.polygon(screen, YELLOW, points)
        pygame.draw.circle(screen, WHITE, (cx, cy), radius, 3)

    # Scanning line
    scan_y = (time * 50) % VIEW_H
    pygame.draw.line(screen, (0,100,255,100), (0,scan_y), (VIEW_W,scan_y), 1)

    if game_won and win_reveal:
        # Reveal overlay
        overlay = pygame.Surface((WIDTH,HEIGHT))
        overlay.set_alpha(200)
        overlay.fill(BLACK)
        screen.blit(overlay, (0,0))
        txt = bigfont.render("REPLICATION COMPLETE", True, GREEN)
        screen.blit(txt, (WIDTH//2 - txt.get_width()//2, HEIGHT//2 - 100))
        txt = font.render(f"TYPE: {win_reveal['name']}", True, WHITE)
        screen.blit(txt, (50, HEIGHT//2))
        # Switch meanings (stub - expand with real mappings)
        for i in range(SWITCHES):
            if win_reveal['switch_effects'][i]:
                txt = font.render(f"SW{i+1}: ACTIVE", True, ORANGE)
                screen.blit(txt, (50, HEIGHT//2 + 30 + i*20))
        txt = font.render("SPACE: NEW UNIVERSE", True, WHITE)
        screen.blit(txt, (50, HEIGHT-50))

    pygame.display.flip()

pygame.quit()
sys.exit()