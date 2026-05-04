// ══════════════════════════════════════
// THREE.JS PARTICLE BACKGROUND
// ══════════════════════════════════════
let renderer, scene, camera, dust;
try {
const bgCanvas = document.getElementById('bgCanvas');
renderer = new THREE.WebGLRenderer({ canvas: bgCanvas, alpha: true, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);

scene = new THREE.Scene();
camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.1, 2000);
camera.position.set(0, 0, 600);

// Stars
const starGeo = new THREE.BufferGeometry();
const STAR_COUNT = 2200;
const sPos = new Float32Array(STAR_COUNT * 3);
const sCol = new Float32Array(STAR_COUNT * 3);
for (let i = 0; i < STAR_COUNT; i++) {
  sPos[i * 3] = (Math.random() - 0.5) * 2600;
  sPos[i * 3 + 1] = (Math.random() - 0.5) * 2600;
  sPos[i * 3 + 2] = (Math.random() - 0.5) * 2600;
  const r = Math.random();
  if (r < 0.38) { sCol[i*3]=0.2; sCol[i*3+1]=0.65; sCol[i*3+2]=1.0; }
  else if (r < 0.7) { sCol[i*3]=0.45; sCol[i*3+1]=0.5; sCol[i*3+2]=1.0; }
  else { sCol[i*3]=0.92; sCol[i*3+1]=0.96; sCol[i*3+2]=1.0; }
}
starGeo.setAttribute('position', new THREE.BufferAttribute(sPos, 3));
starGeo.setAttribute('color', new THREE.BufferAttribute(sCol, 3));
const starMat = new THREE.PointsMaterial({ size: 2.0, vertexColors: true, transparent: true, opacity: 0.88 });
scene.add(new THREE.Points(starGeo, starMat));

// Floating dust
const dustGeo = new THREE.BufferGeometry();
const DUST = 90;
const dPos = new Float32Array(DUST * 3);
for (let i = 0; i < DUST; i++) {
  dPos[i*3] = (Math.random()-0.5)*1400;
  dPos[i*3+1] = (Math.random()-0.5)*900;
  dPos[i*3+2] = Math.random()*200 - 100;
}
dustGeo.setAttribute('position', new THREE.BufferAttribute(dPos, 3));
dust = new THREE.Points(dustGeo, new THREE.PointsMaterial({ size: 5, color: 0x0090ff, transparent: true, opacity: 0.38 }));
scene.add(dust);

// Grid plane
const grid = new THREE.GridHelper(2000, 44, 0x001a3a, 0x000e22);
grid.position.y = -380;
grid.material.opacity = 0.22;
grid.material.transparent = true;
scene.add(grid);

function animateBg() {
  requestAnimationFrame(animateBg);
  scene.children[0].rotation.y += 0.00007;
  scene.children[0].rotation.x += 0.00002;
  dust.rotation.y += 0.00018;
  renderer.render(scene, camera);
}
animateBg();

window.addEventListener('resize', () => {
  renderer.setSize(window.innerWidth, window.innerHeight);
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
});
} catch (e) { console.warn('Three.js background failed to initialize:', e); }

// ══════════════════════════════════════
// CINEMATIC UI CONTROLS
// ══════════════════════════════════════
function applyTheme(theme) {
  const isLight = theme === 'light';
  document.body.classList.toggle('light-mode', isLight);
  const btn = document.getElementById('themeToggle');
  if (btn) btn.textContent = isLight ? 'DARK' : 'LIGHT';
}

function initThemeToggle() {
  const saved = localStorage.getItem('healing-agent-theme');
  applyTheme(saved === 'light' ? 'light' : 'dark');

  const btn = document.getElementById('themeToggle');
  if (!btn) return;
  btn.addEventListener('click', () => {
    const next = document.body.classList.contains('light-mode') ? 'dark' : 'light';
    applyTheme(next);
    localStorage.setItem('healing-agent-theme', next);
  });
}

function initSpotlightEffect() {
  const spot = document.getElementById('bgSpotlight');
  if (!spot) return;
  window.addEventListener('pointermove', (e) => {
    const x = Math.round((e.clientX / window.innerWidth) * 100);
    const y = Math.round((e.clientY / window.innerHeight) * 100);
    spot.style.background = `radial-gradient(420px circle at ${x}% ${y}%, rgba(102,198,255,.30), transparent 75%)`;
  });
}

function initIntroTimecode() {
  const el = document.getElementById('introTimecode');
  if (!el) return;
  let frames = 0;
  const timer = setInterval(() => {
    frames += 1;
    const hh = String(Math.floor(frames / (30 * 60 * 60))).padStart(2, '0');
    const mm = String(Math.floor((frames / (30 * 60)) % 60)).padStart(2, '0');
    const ss = String(Math.floor((frames / 30) % 60)).padStart(2, '0');
    const ff = String(frames % 30).padStart(2, '0');
    el.textContent = `${hh}:${mm}:${ss}:${ff}`;
  }, 33);
  setTimeout(() => clearInterval(timer), 4200);
}

function initCinematicIntro() {
  const intro = document.getElementById('introCinematic');
  if (!intro || !window.gsap) {
    if (intro) intro.style.display = 'none';
    return;
  }
  initIntroTimecode();
  const tl = gsap.timeline({ delay: 0.12 });
  tl.from('.intro-kicker', { opacity: 0, y: 22, duration: 0.45, ease: 'power3.out' })
    .from('.intro-title', { opacity: 0, y: 30, duration: 0.6, ease: 'power3.out' }, '<0.04')
    .from('.intro-sub', { opacity: 0, y: 16, duration: 0.45, ease: 'power3.out' }, '<0.12')
    .from('.intro-time', { opacity: 0, y: 10, duration: 0.4, ease: 'power3.out' }, '<0.08')
    .to(intro, { opacity: 0, duration: 0.7, delay: 0.5, ease: 'power2.inOut', onComplete: () => { intro.style.display = 'none'; } });
}

function initLandingParallax() {
  const landing = document.getElementById('landingView');
  const scene = document.querySelector('.landing-right');
  const robot = document.getElementById('robotWrap');
  const leftPanel = document.querySelector('.hp-left');
  const rightPanel = document.querySelector('.hp-right');
  const rings = document.getElementById('groundRings');
  if (!landing || !scene || !window.gsap) return;

  landing.addEventListener('pointermove', (e) => {
    const nx = (e.clientX / window.innerWidth - 0.5) * 2;
    const ny = (e.clientY / window.innerHeight - 0.5) * 2;
    gsap.to(scene, { x: nx * -8, y: ny * -5, rotateY: nx * -3.4, rotateX: ny * 2.2, duration: 0.5, ease: 'power3.out' });
    if (robot) gsap.to(robot, { x: nx * 9, y: ny * 7, rotateY: nx * 8, duration: 0.52, ease: 'power3.out' });
    if (leftPanel) gsap.to(leftPanel, { x: nx * 18, y: ny * 12, duration: 0.5, ease: 'power3.out' });
    if (rightPanel) gsap.to(rightPanel, { x: nx * -18, y: ny * 12, duration: 0.5, ease: 'power3.out' });
    if (rings) gsap.to(rings, { x: nx * 5, duration: 0.55, ease: 'power3.out' });
  });

  landing.addEventListener('pointerleave', () => {
    gsap.to(scene, { x: 0, y: 0, rotateY: 0, rotateX: 0, duration: 0.7, ease: 'power3.out' });
    if (robot) gsap.to(robot, { x: 0, y: 0, rotateY: 0, duration: 0.7, ease: 'power3.out' });
    if (leftPanel) gsap.to(leftPanel, { x: 0, y: 0, duration: 0.7, ease: 'power3.out' });
    if (rightPanel) gsap.to(rightPanel, { x: 0, y: 0, duration: 0.7, ease: 'power3.out' });
    if (rings) gsap.to(rings, { x: 0, duration: 0.7, ease: 'power3.out' });
  });
}

// ══════════════════════════════════════
// HOLO PANEL FAKE CODE
// ══════════════════════════════════════
const CODE_LINES = [
  'import os, sys, ast',
  'from pathlib import Path',
  'from git import Repo',
  '',
  'def scan_repo(path):',
  '    results = {}',
  '    for root, dirs, files',
  '        for f in files:',
  '            if f.endswith(".py"):',
  '                err = compile(f)',
  '                results[f] = err',
  '    return results',
  '',
  'class HealingAgent:',
  '    def __init__(self, url):',
  '        self.url = url',
  '        self.fixes = []',
  '',
  '    def clone(self):',
  '        Repo.clone_from(',
  '            self.url, self.path)',
  '',
  '    def fix(self, errors):',
  '        for e in errors:',
  '            fix = ai.get_fix(e)',
  '            patch(fix)',
  '',
  '    def commit(self):',
  '        repo.git.add(A=True)',
  '        repo.index.commit(',
  '            "AI Auto Fix")',
  '        origin.push(branch)',
  '',
  '    def run(self):',
  '        subprocess.run(',
  '            ["python", entry])',
];

function fillHoloPanel(el, start) {
  if (!el) return;
  el.innerHTML = '';
  for (let i = 0; i < 18; i++) {
    const idx = (start + i) % CODE_LINES.length;
    const div = document.createElement('div');
    div.textContent = CODE_LINES[idx];
    div.style.cssText = `opacity:${(0.28 + Math.random() * 0.52).toFixed(2)};color:hsl(${192 + Math.floor(Math.random()*36)},78%,60%);`;
    el.appendChild(div);
  }
}

const hpL = document.getElementById('hpCodeLeft');
const hpR = document.getElementById('hpCodeRight');
fillHoloPanel(hpL, 0);
fillHoloPanel(hpR, 10);
setInterval(() => {
  fillHoloPanel(hpL, Math.floor(Math.random() * CODE_LINES.length));
  fillHoloPanel(hpR, Math.floor(Math.random() * CODE_LINES.length));
}, 2800);

// ══════════════════════════════════════
// ROBOT DROP-IN (GSAP)
// ══════════════════════════════════════
function mountLottieRobot(targetEl, existingAnimRef) {
  if (!targetEl) return existingAnimRef;
  if (!window.lottie) {
    attachRobotOverlay(targetEl);
    return existingAnimRef;
  }
  const fallbackMarkup = ROBOT_FALLBACK_MARKUP || targetEl.innerHTML;
  if (existingAnimRef) {
    existingAnimRef.destroy();
  }

  targetEl.innerHTML = '';
  const holder = document.createElement('div');
  holder.className = 'robot-lottie';
  targetEl.appendChild(holder);

  if (targetEl.id === 'robotWrap' || targetEl.id === 'avRobot') {
    const energy = document.createElement('div');
    energy.className = 'robot-energy';
    targetEl.appendChild(energy);
    attachRobotOverlay(targetEl);
  }

  try {
    const anim = window.lottie.loadAnimation({
      container: holder,
      renderer: 'svg',
      loop: true,
      autoplay: true,
      path: 'robot.json',
      rendererSettings: {
        preserveAspectRatio: 'xMidYMid meet',
      },
    });

    anim.addEventListener('data_ready', () => {
      setRobotMetaState('Animation Online', 'ready');
    });

    anim.addEventListener('data_failed', () => {
      targetEl.innerHTML = fallbackMarkup;
      attachRobotOverlay(targetEl);
      setRobotMetaState('Animation Fallback', 'failed');
      console.warn('robot.json failed to load, reverted to fallback robot.');
    });

    return anim;
  } catch (e) {
    targetEl.innerHTML = fallbackMarkup;
    console.warn('Lottie robot failed to load:', e);
    return null;
  }
}

function initLandingRobot() {
  const rw = document.getElementById('robotWrap');
  landingRobotAnim = mountLottieRobot(rw, landingRobotAnim);
  setLottieBehavior(landingRobotAnim, 'idle');
  startLottiePulse('landing');
  startLandingPatrolMotion();
}

function initAnalysisRobot() {
  const avRobot = document.getElementById('evalRobotWrap'); // switched to center wrap
  if (!avRobot) return;
  analysisRobotAnim = mountLottieRobot(avRobot, analysisRobotAnim);
  setLottieBehavior(analysisRobotAnim, 'work');
  startLottiePulse('analysis');
  // startAnalysisPatrolMotion('engage'); // disabled for center robot
}

window.addEventListener('load', () => {
  try {
    initThemeToggle();
    initSpotlightEffect();
    initCursorCinematicFx();
    initCinematicIntro();
    initLandingParallax();
    initTypingRobotReactions();
    loadRobotMetadata();
    initLandingRobot();
    setRobotMood('landing', 'IDLE', 'Awaiting your command.');
    setRobotMood('analysis', 'STANDBY', 'Systems warming up.');
    const rw = document.getElementById('robotWrap');
    if (!rw) return;
    gsap.set(rw, { y: -520, opacity: 0, scale: 0.75 });
    gsap.to(rw, {
      y: 0, opacity: 1, scale: 1,
      duration: 1.5, delay: 0.5, ease: 'bounce.out',
      onComplete: () => gsap.to('#groundRings', { opacity: 1, duration: 0.4 }),
    });
    gsap.to('body', { x: 5, duration: 0.05, delay: 1.85, repeat: 6, yoyo: true, onComplete: () => gsap.set('body', { x: 0 }) });
    gsap.from('.badge-pill', { opacity: 0, y: 18, duration: 0.6, delay: 0.25 });
    gsap.from('.ht-line1', { opacity: 0, x: -28, duration: 0.7, delay: 0.4 });
    gsap.from('.ht-line2', { opacity: 0, x: -28, duration: 0.7, delay: 0.62 });
    gsap.from('.hero-sub', { opacity: 0, y: 16, duration: 0.6, delay: 0.82 });
    gsap.from('.input-zone', { opacity: 0, y: 22, duration: 0.7, delay: 1.0 });
    gsap.from('.feature-row', { opacity: 0, y: 14, duration: 0.5, delay: 1.18 });
    gsap.from('.holo-panel', { opacity: 0, scale: 0.82, duration: 0.9, delay: 1.6, stagger: 0.3 });
  } catch (e) { console.warn('GSAP intro animations failed:', e); }
});

// ══════════════════════════════════════
// STATE
// ══════════════════════════════════════
const STAGES = ['clone', 'scan', 'fix', 'run', 'push', 'done'];
const STAGE_INFO = {
  clone: ['CLONING',   'Fetching repository from GitHub'],
  scan:  ['SCANNING',  'Analyzing Python source files'],
  fix:   ['FIXING',    'AI is repairing detected errors'],
  run:   ['TESTING',   'Executing repaired codebase'],
  push:  ['PUSHING',   'Committing and pushing to remote'],
  done:  ['COMPLETE',  'All tasks finished successfully'],
};
const PANEL_MAP = { clone: 'cloneCard', scan: 'scanCard', fix: 'fixCard', run: 'executionCard', push: 'pushCard' };
const ARC_LEN = 879;
const STAGE_PROGRESS = { clone: 15, scan: 38, fix: 62, run: 80, push: 92, done: 100 };

let stageIndex = -1;
let streamSource = null;
let currentFixFile = '';

// ══════════════════════════════════════
// ELEMENT REFS
// ══════════════════════════════════════
const repoInput  = document.getElementById('repoInput');
const analyzeBtn = document.getElementById('analyzeBtn');
const consoleEl  = document.getElementById('newConsole'); // switched to new terminal
const executionEl = document.getElementById('executionBody');
const stageLabel = document.getElementById('stageLabel');
const stageSub   = document.getElementById('stageSub');
const stageArc   = document.getElementById('stageArc');
const cloneBody  = document.getElementById('cloneBody');
const scanBody   = document.getElementById('scanBody');
const fixBody    = document.getElementById('fixBody');
const pushBody   = document.getElementById('pushBody');
const statusText = document.getElementById('statusText');
const jobIdEl    = document.getElementById('jobId');
const robotWrap  = document.getElementById('robotWrap');
const evalRobotWrap = document.getElementById('evalRobotWrap'); // new
const inputShell = document.getElementById('inputShell');
const timeline   = document.getElementById('timeline');
const repoOwner  = document.getElementById('repoOwner');
// File scanner + progress refs
const avRobotEl    = document.getElementById('avRobot');
const gpcBranchEl  = document.getElementById('gpcBranchName');
const gpcPushedEl  = document.getElementById('gpcPushedInfo');
const gpcCommitEl  = document.getElementById('gpcCommitMsg');
const robotCodeLinesEl = document.getElementById('robotCodeLines');
const rbWindowLeftBody = document.getElementById('rbWindowLeftBody');
const rbWindowRightBody = document.getElementById('rbWindowRightBody');
const miniTreeList = document.getElementById('newTreeList'); // switched to new tree
const miniCodePreview = document.getElementById('holoCodePreview'); // switched to holo
const miniActiveFile = document.getElementById('miniActiveFile');
const avCenterTop = document.querySelector('.av-center-top');
const landingRobotMoodEl = document.getElementById('landingRobotMood');
const landingRobotLineEl = document.getElementById('landingRobotLine');
const analysisRobotMoodEl = document.getElementById('analysisRobotMood');
const analysisRobotLineEl = document.getElementById('analysisRobotLine');
const cursorCinematicEl = document.getElementById('cursorCinematic');
const editorCodeBg = document.getElementById('editorCodeBg'); // new
const ROBOT_FALLBACK_MARKUP = robotWrap ? robotWrap.innerHTML : '';

let landingRobotAnim = null;
let analysisRobotAnim = null;
const fileStateMap = {};
let typingMoodTimer = null;
let landingPatrolTween = null;
let analysisPatrolTween = null;
let analyzeLinkTokenEl = null;
let landingAnimPulseId = null;
let analysisAnimPulseId = null;
const robotTimelineMeta = {
  frameStart: 0,
  frameEnd: 180,
  frameCount: 180,
};

function setRobotMood(scope, mood, line) {
  if (scope === 'landing') {
    if (landingRobotMoodEl) landingRobotMoodEl.textContent = mood;
    if (landingRobotLineEl) landingRobotLineEl.textContent = line;
    if (robotWrap) robotWrap.classList.toggle('listening', /LISTEN|FOCUS|READ|THINK/i.test(mood));
    return;
  }
  if (scope === 'analysis') {
    if (analysisRobotMoodEl) analysisRobotMoodEl.textContent = mood;
    if (analysisRobotLineEl) analysisRobotLineEl.textContent = line;
    if (avRobotEl) avRobotEl.classList.toggle('listening', /SCAN|FOCUS|THINK|FIX/i.test(mood));
  }
}

function attachRobotOverlay(targetEl) {
  if (!targetEl || targetEl.querySelector('.robot-overlay')) return;
  const overlay = document.createElement('div');
  overlay.className = 'robot-overlay';
  overlay.innerHTML = '<div class="robot-eye-proxy"><span class="eye"></span><span class="eye"></span></div><div class="robot-orbiters"><span class="o1"></span><span class="o2"></span><span class="o3"></span></div>';
  targetEl.appendChild(overlay);
}

function setRobotGaze(clientX, clientY) {
  [robotWrap, avRobotEl].forEach((el) => {
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    const gx = Math.max(-1, Math.min(1, (clientX - cx) / (rect.width / 2))) * 3;
    const gy = Math.max(-1, Math.min(1, (clientY - cy) / (rect.height / 2))) * 3;
    el.style.setProperty('--gx', `${gx.toFixed(2)}px`);
    el.style.setProperty('--gy', `${gy.toFixed(2)}px`);
  });
}

function initCursorCinematicFx() {
  if (!cursorCinematicEl || window.matchMedia('(max-width: 900px)').matches) return;
  let tx = window.innerWidth / 2;
  let ty = window.innerHeight / 2;
  let x = tx;
  let y = ty;
  const tail = cursorCinematicEl.querySelector('.cc-tail');

  window.addEventListener('pointermove', (e) => {
    tx = e.clientX;
    ty = e.clientY;
    setRobotGaze(e.clientX, e.clientY);
  });

  const animate = () => {
    x += (tx - x) * 0.22;
    y += (ty - y) * 0.22;
    const angle = Math.atan2(ty - y, tx - x) * (180 / Math.PI);
    cursorCinematicEl.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
    if (tail) tail.style.transform = `rotate(${angle}deg)`;
    requestAnimationFrame(animate);
  };
  animate();
}

function initTypingRobotReactions() {
  if (!repoInput) return;
  repoInput.addEventListener('focus', () => setRobotMood('landing', 'LISTENING', 'I am watching your repository input.'));
  repoInput.addEventListener('blur', () => {
    setRobotMood('landing', 'IDLE', 'Awaiting your command.');
    if (robotWrap) robotWrap.classList.remove('listening');
  });
  repoInput.addEventListener('input', () => {
    const typed = repoInput.value.trim();
    if (!typed) setRobotMood('landing', 'IDLE', 'Awaiting your command.');
    else if (typed.length < 18) setRobotMood('landing', 'FOCUSING', 'Reading input signal...');
    else setRobotMood('landing', 'LOCKED', 'Target repository acquired.');

    if (typingMoodTimer) clearTimeout(typingMoodTimer);
    typingMoodTimer = setTimeout(() => {
      if (repoInput === document.activeElement && repoInput.value.trim()) {
        setRobotMood('landing', 'READY', 'Press ANALYZE to launch mission.');
      }
    }, 1200);
  });
}

function startLandingPatrolMotion() {
  if (!window.gsap) return;
  const actor = document.querySelector('#robotWrap .robot-lottie') || document.querySelector('#robotWrap .robot-svg');
  if (!actor) return;
  if (landingPatrolTween) landingPatrolTween.kill();
  landingPatrolTween = gsap.to(actor, {
    y: -6,
    rotateZ: -1.4,
    duration: 1.35,
    ease: 'sine.inOut',
    repeat: -1,
    yoyo: true,
  });
}

function startAnalysisPatrolMotion(mode = 'idle') {
  if (!window.gsap) return;
  const actor = document.querySelector('#avRobot .robot-lottie') || document.querySelector('#avRobot .robot-svg');
  if (!actor) return;
  if (analysisPatrolTween) analysisPatrolTween.kill();

  const speed = mode === 'scan' || mode === 'fix' || mode === 'run' ? 0.44 : mode === 'done' ? 0.9 : 0.65;
  const shift = mode === 'done' ? 3 : 6;
  analysisPatrolTween = gsap.to(actor, {
    y: -shift,
    rotateZ: mode === 'done' ? 0.8 : -1.8,
    duration: speed,
    ease: 'sine.inOut',
    repeat: -1,
    yoyo: true,
  });
}

function resolveRobotSegments() {
  const start = Number(robotTimelineMeta.frameStart) || 0;
  const end = Number(robotTimelineMeta.frameEnd) || 180;
  const total = Math.max(12, end - start);
  const at = (ratio) => Math.round(start + total * ratio);
  return {
    idle: [at(0.00), at(0.98)],
    work: [at(0.18), at(0.94)],
    throw: [at(0.36), at(0.72)],
    alert: [at(0.42), at(0.88)],
    done: [at(0.00), at(0.98)],
  };
}

function setLottieBehavior(anim, mode = 'idle') {
  if (!anim || typeof anim.setSpeed !== 'function') return;
  const segmentMap = resolveRobotSegments();
  const speedMap = {
    idle: 1.0,
    work: 1.55,
    throw: 1.95,
    alert: 1.75,
    done: 1.15,
  };

  try {
    anim.setSubframe(true);
    anim.setDirection(1);
    anim.setSpeed(speedMap[mode] || 1.0);
    anim.playSegments(segmentMap[mode] || segmentMap.idle, true);
  } catch (e) {
    console.warn('Failed updating robot Lottie behavior:', e);
  }
}

function startLottiePulse(scope) {
  const isLanding = scope === 'landing';
  const currentId = isLanding ? landingAnimPulseId : analysisAnimPulseId;
  if (currentId) clearInterval(currentId);

  const timer = setInterval(() => {
    const anim = isLanding ? landingRobotAnim : analysisRobotAnim;
    if (!anim) return;
    if (isLanding) {
      const mode = robotWrap && robotWrap.classList.contains('walking')
        ? 'throw'
        : robotWrap && robotWrap.classList.contains('working')
          ? 'work'
          : 'idle';
      setLottieBehavior(anim, mode);
      return;
    }

    const active = avRobotEl && avRobotEl.classList.contains('working');
    const mode = active ? (Math.random() < 0.2 ? 'alert' : 'work') : 'idle';
    setLottieBehavior(anim, mode);
  }, isLanding ? 1400 : 1100);

  if (isLanding) landingAnimPulseId = timer;
  else analysisAnimPulseId = timer;
}

function clearAnalyzeLinkToken() {
  if (analyzeLinkTokenEl) {
    analyzeLinkTokenEl.remove();
    analyzeLinkTokenEl = null;
  }
}

function playAnalyzeRobotCaptureSequence(repoUrl) {
  if (!window.gsap || !robotWrap || !inputShell || !repoInput) return Promise.resolve();

  clearAnalyzeLinkToken();
  const displayUrl = (extractOwnerRepo(repoUrl) || repoUrl).replace(/^https?:\/\/github\.com\//, '');
  analyzeLinkTokenEl = document.createElement('div');
  analyzeLinkTokenEl.className = 'analyze-link-token';
  analyzeLinkTokenEl.textContent = displayUrl;
  document.body.appendChild(analyzeLinkTokenEl);

  const inputRect = repoInput.getBoundingClientRect();
  const shellRect = inputShell.getBoundingClientRect();
  const robotRect = robotWrap.getBoundingClientRect();

  const tokenX = inputRect.left + inputRect.width * 0.5;
  const tokenY = inputRect.top + inputRect.height * 0.5;
  const robotX = robotRect.left + robotRect.width * 0.5;
  const robotY = robotRect.top + robotRect.height * 0.38;
  const dx = (shellRect.left + 36) - robotRect.left;

  gsap.set(analyzeLinkTokenEl, {
    x: tokenX,
    y: tokenY,
    xPercent: -50,
    yPercent: -50,
    opacity: 0,
    scale: 0.86,
    rotate: 0,
  });

  setRobotMood('landing', 'TARGET LOCK', 'Acquiring repository link payload...');
  setLottieBehavior(landingRobotAnim, 'throw');
  robotWrap.classList.add('walking');

  return new Promise((resolve) => {
    const tl = gsap.timeline({ onComplete: resolve });
    tl.to(robotWrap, { x: dx, y: -14, duration: 0.92, ease: 'power2.inOut' })
      .to(analyzeLinkTokenEl, { opacity: 1, scale: 1, duration: 0.24, ease: 'power1.out' }, '<0.08')
      .to(analyzeLinkTokenEl, { x: robotX + 18, y: robotY, duration: 0.36, ease: 'power2.out' })
      .add(() => setRobotMood('landing', 'THROW', 'Dispatching link to mission core.'))
      .to(analyzeLinkTokenEl, {
        x: window.innerWidth * 0.56,
        y: -120,
        rotate: 16,
        scale: 0.88,
        opacity: 0,
        duration: 0.9,
        ease: 'power2.in',
      })
      .to(robotWrap, { x: 0, y: 0, duration: 0.68, ease: 'power3.out' }, '<0.2')
      .add(() => {
        robotWrap.classList.remove('walking');
        setLottieBehavior(landingRobotAnim, 'work');
        setRobotMood('landing', 'ENGAGED', 'Launching analysis sequence...');
        clearAnalyzeLinkToken();
      });
  });
}

function setRobotMetaValue(key, value) {
  document.querySelectorAll(`[data-robot-meta="${key}"]`).forEach((node) => {
    node.textContent = value;
  });
}

function setRobotMetaState(stateText, tone) {
  const stateEl = document.getElementById('robotMetaState');
  const block = document.getElementById('robotTelemetry');
  if (stateEl) stateEl.textContent = stateText;
  if (!block) return;
  block.classList.remove('ready', 'failed');
  if (tone === 'ready' || tone === 'failed') block.classList.add(tone);
}

async function loadRobotMetadata() {
  setRobotMetaState('Loading...', null);
  try {
    const res = await fetch('robot.json');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    const fps = Number(data.fr) || 0;
    const frameStart = Number(data.ip) || 0;
    const frameEnd = Number(data.op) || 0;
    const frameCount = Math.max(0, frameEnd - frameStart);
    const durationSec = fps > 0 ? (frameCount / fps).toFixed(2) : '--';
    const width = Number(data.w) || 0;
    const height = Number(data.h) || 0;

    robotTimelineMeta.frameStart = frameStart;
    robotTimelineMeta.frameEnd = frameEnd;
    robotTimelineMeta.frameCount = frameCount;

    setRobotMetaValue('version', String(data.v || '--'));
    setRobotMetaValue('fps', fps > 0 ? String(fps) : '--');
    setRobotMetaValue('frames', frameCount > 0 ? String(frameCount) : '--');
    setRobotMetaValue('size', width && height ? `${width}x${height}` : '--');
    setRobotMetaValue('layers', Array.isArray(data.layers) ? String(data.layers.length) : '--');
    setRobotMetaValue('duration', durationSec === '--' ? '--' : `${durationSec}s`);
    setRobotMetaState('Manifest Ready', 'ready');
  } catch (e) {
    setRobotMetaState('Manifest Unavailable', 'failed');
    console.warn('Failed to read robot.json metadata:', e);
  }
}

// ══════════════════════════════════════
// TERMINAL
// ══════════════════════════════════════
function appendLog(line) {
  if (!consoleEl) return;
  const div = document.createElement('div');
  div.className = 'line';
  
  // Add tags as seen in design
  let tag = '[INFO]';
  let type = 'info';
  const lower = line.toLowerCase();
  
  if (lower.includes('success') || lower.includes('complete')) { tag = '[SUCCESS]'; type = 'success'; }
  else if (lower.includes('debug')) { tag = '[DEBUG]'; type = 'debug'; }
  else if (lower.includes('ai') || lower.includes('fixing')) { tag = '[AI]'; type = 'ai'; }
  else if (lower.includes('status') || lower.includes('memory')) { tag = '[STATUS]'; type = 'status'; }
  else if (lower.includes('error') || lower.includes('fail')) { tag = '[ERROR]'; type = 'error'; }
  
  div.classList.add(type);
  div.textContent = `${tag} ${line.replace(/^\[[^\]]+\]\s*/, '')}`;
  
  consoleEl.appendChild(div);
  consoleEl.scrollTop = consoleEl.scrollHeight;
}

function initEditorBg() {
  if (!editorCodeBg) return;
  const lines = [
    'import phoenix from "@phoenix/core";',
    'const synapse = new SynapseAI();',
    'async function optimize(code) {',
    '  const results = await synapse.analyze(code);',
    '  return results.map(r => r.fix());',
    '}',
    'export default optimize;',
    '// Neural Codeflow v2.1',
    '// Scanning for defects...',
    '// Optimization pulse active'
  ];
  let code = '';
  for (let i = 0; i < 100; i++) {
    code += lines[Math.floor(Math.random() * lines.length)] + '\n';
  }
  editorCodeBg.textContent = code;
  
  let top = 0;
  setInterval(() => {
    top += 0.5;
    if (top > 500) top = 0;
    editorCodeBg.style.transform = `translateY(-${top}px)`;
  }, 50);
}

function setScannerActive(active) {
  // Toggle scanning effect on center robot or scanline
  if (evalRobotWrap) evalRobotWrap.classList.toggle('scanning', !!active);
}

function addToPanel(el, text) {
  if (!el) return;
  const d = document.createElement('div');
  d.className = 'panel-line'; // match sidebar panel text
  d.textContent = text;
  el.appendChild(d);
  el.scrollTop = el.scrollHeight;
}

function appendConsoleLine(el, line) {
  if (!el) return;
  const div = document.createElement('div');
  div.className = 'line info';
  div.textContent = line;
  el.appendChild(div);
  el.scrollTop = el.scrollHeight;
}

// ══════════════════════
// ROBOT HUD
// ══════════════════════
function formatHudLine(line) {
  return line
    .replace(/^\[[^\]]+\]\s*/g, '')
    .replace(/https?:\/\/github\.com\//g, 'gh/')
    .trim()
    .slice(0, 64) || '...';
}

function pushHudLine(line) {
  if (!robotCodeLinesEl) return;
  const raw = line.toLowerCase();
  const row = document.createElement('div');
  row.className = 'rfs-line';
  let tag = 'LOG';
  if (raw.includes('scan') || raw.includes('checking')) tag = 'SCAN';
  else if (raw.includes('fix') || raw.includes('patch')) { tag = 'FIX'; row.classList.add('fix'); }
  else if (raw.includes('error') || raw.includes('failed')) { tag = 'ERR'; row.classList.add('err'); }
  row.innerHTML = `<span class="tag">${tag}</span><span>${formatHudLine(line)}</span>`;
  robotCodeLinesEl.appendChild(row);
  while (robotCodeLinesEl.childNodes.length > 8) robotCodeLinesEl.removeChild(robotCodeLinesEl.firstChild);
}

function pushSideWindowLine(line, target) {
  if (!target) return;
  const d = document.createElement('div');
  d.textContent = formatHudLine(line);
  target.appendChild(d);
  while (target.childNodes.length > 6) target.removeChild(target.firstChild);
}

function streamToRobotHud(line) {
  pushHudLine(line);
  const t = line.toLowerCase();
  if (t.includes('scan') || t.includes('check')) pushSideWindowLine(line, rbWindowLeftBody);
  if (t.includes('fix') || t.includes('patch') || t.includes('error')) pushSideWindowLine(line, rbWindowRightBody);
}

function resetRobotHud() {
  if (robotCodeLinesEl) robotCodeLinesEl.innerHTML = '';
  if (rbWindowLeftBody) rbWindowLeftBody.innerHTML = '';
  if (rbWindowRightBody) rbWindowRightBody.innerHTML = '';
  [
    'init scanner session',
    'awaiting repository clone',
    'monitoring python files',
  ].forEach((l) => pushSideWindowLine(l, rbWindowLeftBody));
  [
    'fix engine idle',
    'patch queue empty',
    'waiting for scan output',
  ].forEach((l) => pushSideWindowLine(l, rbWindowRightBody));
}

// ══════════════════════
// FILE TREE
// ══════════════════════
const fileMap = {};
const treeFolders = new Set();
const treeFiles = new Set();
const codeByFile = {};
let currentPreviewFile = '';
let githubRepoRef = null;

function _clearPlaceholder() {
  const ph = document.getElementById('fspPlaceholder');
  if (ph) ph.remove();
}

function resetMiniWindow() {
  treeFolders.clear();
  treeFiles.clear();
  currentPreviewFile = '';
  Object.keys(codeByFile).forEach((k) => delete codeByFile[k]);
  if (miniTreeList) miniTreeList.innerHTML = '';
  if (miniCodePreview) miniCodePreview.textContent = '';
  if (miniActiveFile) miniActiveFile.textContent = 'waiting...';
}

function renderMiniTree() {
  if (!miniTreeList) return;
  miniTreeList.innerHTML = '';
  const folderItems = Array.from(treeFolders).sort();
  const fileItems = Array.from(treeFiles).sort();

  folderItems.forEach((folder) => {
    const depth = folder.split('/').filter(Boolean).length - 1;
    const row = document.createElement('div');
    row.className = 'msw-tree-row folder';
    row.style.paddingLeft = `${5 + depth * 8}px`;
    row.innerHTML = '<span class="tree-icon">▸</span><span>' + folder.split('/').filter(Boolean).slice(-1)[0] + '</span>';
    miniTreeList.appendChild(row);
  });

  fileItems.forEach((file) => {
    const depth = file.split('/').length - 1;
    const row = document.createElement('div');
    row.className = 'msw-tree-row file' + (file === currentPreviewFile ? ' active' : '');
    row.dataset.file = file;
    row.style.paddingLeft = `${5 + depth * 8}px`;
    row.innerHTML = '<span class="tree-icon">•</span><span>' + file.split('/').slice(-1)[0] + '</span>';
    row.addEventListener('click', () => {
      currentPreviewFile = file;
      if (miniActiveFile) miniActiveFile.textContent = file;
      if (miniCodePreview) miniCodePreview.textContent = (codeByFile[file] || []).join('\n');
      if (!codeByFile[file] || codeByFile[file].length === 0) {
        fetchGithubFileContent(file);
      }
      renderMiniTree();
      row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
    miniTreeList.appendChild(row);
  });
}

function focusFileInTree(filePath) {
  if (!filePath) return;
  const clean = filePath.replace(/\\/g, '/');
  currentPreviewFile = clean;
  if (miniActiveFile) miniActiveFile.textContent = clean;
  if (miniCodePreview) miniCodePreview.textContent = (codeByFile[clean] || []).join('\n');
  renderMiniTree();

  if (miniTreeList) {
    const row = miniTreeList.querySelector(`[data-file="${clean.replace(/"/g, '\\"')}"]`);
    if (row) row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
}

function ingestTreePath(filePath) {
  if (!filePath) return;
  const clean = filePath.replace(/\\/g, '/').replace(/^\.\//, '');
  const parts = clean.split('/');
  let accum = '';
  for (let i = 0; i < parts.length - 1; i++) {
    accum += parts[i] + '/';
    treeFolders.add(accum);
  }
  treeFiles.add(clean);
  if (!currentPreviewFile) currentPreviewFile = clean;
  renderMiniTree();
}

function ingestCodeLine(filePath, lineNo, codeText) {
  if (!filePath) return;
  const clean = filePath.replace(/\\/g, '/');
  if (!codeByFile[clean]) codeByFile[clean] = [];
  const label = String(lineNo).padStart(3, ' ');
  const line = `${label}  ${codeText}`;
  codeByFile[clean].push(line);
  if (codeByFile[clean].length > 40) codeByFile[clean] = codeByFile[clean].slice(-40);

  if (!currentPreviewFile) currentPreviewFile = clean;
  if (currentPreviewFile === clean) {
    if (miniCodePreview) miniCodePreview.textContent = codeByFile[clean].join('\n');
    if (miniActiveFile) miniActiveFile.textContent = clean;
  }
}

function noteFileMutation(filePath, note) {
  if (!filePath) return;
  const clean = filePath.replace(/\\/g, '/');
  const currentLen = (codeByFile[clean] || []).length;
  ingestCodeLine(clean, currentLen + 1, `# ${note}`);
}

function parseStructuredLog(line) {
  const treeMatch = line.match(/^\[TREE\]\s+(.+)$/);
  if (treeMatch) {
    ingestTreePath(treeMatch[1].trim());
    return true;
  }

  const codeMatch = line.match(/^\[CODE\]\s+(.+?):(\d+):(.*)$/);
  if (codeMatch) {
    ingestTreePath(codeMatch[1].trim());
    ingestCodeLine(codeMatch[1].trim(), Number(codeMatch[2]), codeMatch[3]);
    return true;
  }
  return false;
}

function parseRepoRef(url) {
  try {
    const parsed = new URL(url);
    const parts = parsed.pathname.split('/').filter(Boolean);
    if (parts.length < 2) return null;
    return {
      owner: parts[0],
      repo: parts[1].replace(/\.git$/, ''),
      branch: null,
    };
  } catch {
    return null;
  }
}

async function syncGithubTree(repoUrl) {
  githubRepoRef = parseRepoRef(repoUrl);
  if (!githubRepoRef) return;

  try {
    const metaRes = await fetch(`https://api.github.com/repos/${githubRepoRef.owner}/${githubRepoRef.repo}`);
    if (!metaRes.ok) return;
    const meta = await metaRes.json();
    githubRepoRef.branch = meta.default_branch || 'main';

    const treeRes = await fetch(`https://api.github.com/repos/${githubRepoRef.owner}/${githubRepoRef.repo}/git/trees/${githubRepoRef.branch}?recursive=1`);
    if (!treeRes.ok) return;
    const treeData = await treeRes.json();
    const files = (treeData.tree || []).filter((n) => n.type === 'blob');

    files.forEach((f) => ingestTreePath(f.path));

    const preload = files
      .filter((f) => /\.(py|js|ts|tsx|json|css|html|md)$/i.test(f.path))
      .slice(0, 28);
    await Promise.allSettled(preload.map((f) => fetchGithubFileContent(f.path)));
  } catch (e) {
    console.warn('GitHub tree sync failed:', e);
  }
}

async function fetchGithubFileContent(filePath) {
  if (!githubRepoRef || !filePath) return;
  if (codeByFile[filePath] && codeByFile[filePath].length > 0) return;

  try {
    const rawUrl = `https://raw.githubusercontent.com/${githubRepoRef.owner}/${githubRepoRef.repo}/${githubRepoRef.branch}/${filePath}`;
    const res = await fetch(rawUrl);
    if (!res.ok) return;
    const text = await res.text();
    if (text.includes('\u0000')) {
      codeByFile[filePath] = ['  1  [binary file preview unavailable]'];
      return;
    }

    const lines = text.split('\n').map((ln, idx) => `${String(idx + 1).padStart(4, ' ')}  ${ln}`);
    codeByFile[filePath] = lines;
    if (currentPreviewFile === filePath) {
      if (miniCodePreview) miniCodePreview.textContent = lines.join('\n');
      if (miniActiveFile) miniActiveFile.textContent = filePath;
    }
  } catch (e) {
    console.warn('Failed loading file content from GitHub:', filePath, e);
  }
}

function addFileToTree(filename) {
  if (!filename || fileMap[filename]) return fileMap[filename] || null;
  _clearPlaceholder();
  const list = document.getElementById('fspList');
  if (!list) return null;
  const row = document.createElement('div');
  row.className = 'fsp-file-row';
  row.dataset.file = filename;
  row.innerHTML = `<svg class="fsp-file-icon" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/></svg><span class="fsp-file-name">${filename}</span><span class="fsp-file-status">—</span>`;
  list.appendChild(row);
  fileMap[filename] = row;
  const cnt = Object.keys(fileMap).length;
  const cntEl = document.getElementById('fspFileCount');
  if (cntEl) cntEl.textContent = `${cnt} file${cnt !== 1 ? 's' : ''}`;
  return row;
}

function scanFile(filename) {
  if (!filename) return;
  const row = fileMap[filename] || addFileToTree(filename);
  if (!row) return;
  document.querySelectorAll('.fsp-file-row.scanning').forEach(r => r.classList.remove('scanning'));
  row.classList.remove('fixed', 'error', 'no-error');
  row.classList.add('scanning');
  const st = row.querySelector('.fsp-file-status');
  if (st) { st.textContent = 'scanning...'; st.className = 'fsp-file-status scanning'; }
  // Animate scan beam to this row
  const beam = document.getElementById('fspScanBeam');
  const panel = document.getElementById('fileScanPanel');
  if (beam && panel) {
    const pr = panel.getBoundingClientRect();
    const rr = row.getBoundingClientRect();
    beam.style.top = (rr.top - pr.top + rr.height / 2) + 'px';
    beam.style.opacity = '1';
  }
  row.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  focusFileInTree(filename);
}

function markFile(filename, state) {
  if (!filename) return;
  const row = fileMap[filename] || addFileToTree(filename);
  if (!row) return;
  fileStateMap[filename] = state;
  row.classList.remove('scanning', 'fixed', 'error', 'no-error');
  row.classList.add(state);
  const st = row.querySelector('.fsp-file-status');
  if (st) {
    st.textContent = state === 'fixed' ? '✓ fixed' : state === 'error' ? '✗ error' : state === 'no-error' ? '✓ no error' : state;
    st.className = `fsp-file-status ${state}`;
  }
  if (state === 'fixed' || state === 'error' || state === 'no-error') {
    const beam = document.getElementById('fspScanBeam');
    if (beam) beam.style.opacity = '0';
  }
}

// ══════════════════════
// PROGRESS
// ══════════════════════
function updateProgress(pct) {
  const circ = document.getElementById('progressCircle');
  const pctEl = document.getElementById('progressPct');
  const fill  = document.getElementById('progressBarFill');
  const ppct  = document.getElementById('progressBarPct');
  if (circ) circ.style.strokeDashoffset = (226.2 - (pct / 100) * 226.2).toFixed(2);
  if (pctEl) pctEl.textContent = Math.round(pct) + '%';
  if (fill) fill.style.width = pct + '%';
  if (ppct) ppct.textContent = Math.round(pct) + '%';
}

// ══════════════════════
// PUSH VISUALIZATION
// ══════════════════════
function updatePushViz(line) {
  const branchMatch = line.match(/branch[:\s]+([a-zA-Z0-9_\-\/]+)/i) || line.match(/(ai[-_][a-zA-Z0-9_\-]+)/i);
  if (branchMatch && gpcBranchEl) gpcBranchEl.textContent = branchMatch[1];
  if (/push|commit/i.test(line)) {
    if (gpcPushedEl) { gpcPushedEl.style.display = 'flex'; }
    if (gpcCommitEl) gpcCommitEl.textContent = line.length > 55 ? line.slice(0, 55) + '…' : line;
    const pc = document.getElementById('pushCard');
    if (pc) pc.classList.add('push-success');
  }
}

// ══════════════════════════════════════
// STAGE
// ══════════════════════════════════════
function setStage(name) {
  const idx = STAGES.indexOf(name);
  if (idx === -1 || idx <= stageIndex) return;
  stageIndex = idx;

  const info = STAGE_INFO[name];
  if (stageLabel) stageLabel.textContent = info[0];
  if (stageSub) stageSub.textContent = info[1];

  // Arc progress
  if (stageArc) {
    const offset = ARC_LEN - ARC_LEN * ((idx + 1) / STAGES.length);
    stageArc.style.strokeDashoffset = offset;
  }

  // Timeline
  if (timeline) {
    timeline.querySelectorAll('li').forEach((li, i) => {
      li.classList.toggle('done', i < idx);
      li.classList.toggle('active', i === idx);
    });
  }

  // Panel highlight
  document.querySelectorAll('.av-card').forEach(c => c.classList.remove('active'));
  if (PANEL_MAP[name]) {
    const t = document.getElementById(PANEL_MAP[name]);
    if (t) t.classList.add('active');
  }

  // Robot states
  if (robotWrap) {
    if (name === 'done') { robotWrap.classList.remove('working'); robotWrap.classList.add('burst'); }
    else robotWrap.classList.add('working');
  }
  const avR = document.getElementById('avRobot');
  if (avR) {
    if (name === 'done') { avR.classList.remove('working'); avR.classList.add('burst'); }
    else avR.classList.add('working');
  }

  if (name === 'clone') setRobotMood('analysis', 'SYNCING', 'Locking repository stream...');
  else if (name === 'scan') setRobotMood('analysis', 'SCANNING', 'Sweeping source tree for defects.');
  else if (name === 'fix') setRobotMood('analysis', 'PATCHING', 'Generating and validating AI fixes.');
  else if (name === 'run') setRobotMood('analysis', 'EXECUTING', 'Running repaired code path.');
  else if (name === 'push') setRobotMood('analysis', 'PUBLISHING', 'Shipping commit to remote branch.');
  else if (name === 'done') setRobotMood('analysis', 'MISSION COMPLETE', 'All systems green.');
  setLottieBehavior(analysisRobotAnim, name === 'done' ? 'done' : 'work');
  startAnalysisPatrolMotion(name);

  // Progress
  if (STAGE_PROGRESS[name] !== undefined) updateProgress(STAGE_PROGRESS[name]);
}

function mapLogToStage(line) {
  parseStructuredLog(line);
  streamToRobotHud(line);

  const t = line.toLowerCase();
  const pyMatch = line.match(/[\w\/\-\.\\]+\.py\b/);
  const filePath = pyMatch ? pyMatch[0].replace(/\\/g, '/') : null;
  const filename = filePath ? filePath.split('/').pop() : null;

  // Extract repo URL for file panel header
  const urlMatch = line.match(/https?:\/\/github\.com\/(\S+)/);
  if (urlMatch) {
    const rn = document.getElementById('fspRepoName');
    if (rn) rn.textContent = urlMatch[1].replace(/\.git$/, '').replace(/["'\s]+$/, '') + '/';
  }

  if (filename) {
    addFileToTree(filename);
    ingestTreePath(filename);
    focusFileInTree(filename);
    noteFileMutation(filename, `scan> ${formatHudLine(line)}`);
  }

  const scanNoError = line.match(/^✅\s+(.+?\.py)\s+→\s+No issues/i);
  if (scanNoError) {
    const f = scanNoError[1].split(/[\\/]/).pop();
    addFileToTree(f);
    markFile(f, 'no-error');
  }

  const scanError = line.match(/^❌\s+(.+?\.py)\s+→\s+Error detected/i);
  if (scanError) {
    const f = scanError[1].split(/[\\/]/).pop();
    addFileToTree(f);
    markFile(f, 'error');
    
    // Update AI Analysis stats
    const errEl = document.querySelector('.stat-item.err strong');
    if (errEl) errEl.textContent = parseInt(errEl.textContent) + 1;
  }
  
  const warnMatch = line.match(/warning/i);
  if (warnMatch) {
    const warnEl = document.querySelector('.stat-item.warn strong');
    if (warnEl) warnEl.textContent = parseInt(warnEl.textContent) + 1;
  }

  const fixTarget = line.match(/Fixing file:\s+(.+?\.py)/i);
  if (fixTarget) {
    currentFixFile = fixTarget[1].split(/[\\/]/).pop();
    scanFile(currentFixFile);
    focusFileInTree(currentFixFile);
    noteFileMutation(currentFixFile, 'AI fix session started');
  }

  if (/issue resolved/i.test(t) && currentFixFile) {
    markFile(currentFixFile, 'fixed');
    noteFileMutation(currentFixFile, 'Issue resolved by AI patch');
  }

  if (executionLine) {
    if (executionEl) {
      const div = document.createElement('div');
      div.className = 'line info';
      div.textContent = line;
      executionEl.appendChild(div);
      executionEl.scrollTop = executionEl.scrollHeight;
    }
  }

  if (t.includes('cloning repository') || t.includes('pulling latest changes') || t.includes('cloning into')) {
    setStage('clone');
    setScannerActive(false);
    addToPanel(cloneBody, line);
  }
  else if (t.includes('scanning repository') || t.includes('scanning all python') || (t.includes('found') && t.includes('python'))) {
    setStage('scan');
    setScannerActive(true);
    addToPanel(scanBody, line);
    if (filename) scanFile(filename);
  }
  else if ((t.includes('scanning') || t.includes('checking file') || t.includes('analysing')) && filename) {
    if (stageIndex < 1) setStage('scan');
    setScannerActive(true);
    addToPanel(scanBody, line);
    scanFile(filename);
  }
  else if (t.includes('fixing file') || t.includes('fix applied') || t.includes('patch applied')) {
    setStage('fix');
    setScannerActive(true);
    addToPanel(fixBody, line);
    if (filename && !t.includes('fixing file') && fileStateMap[filename] !== 'no-error') {
      markFile(filename, 'fixed');
      noteFileMutation(filename, 'Patch applied');
    }
    if (robotWrap) { robotWrap.classList.add('burst'); setTimeout(() => robotWrap.classList.remove('burst'), 680); }
    const avR = document.getElementById('avRobot');
    if (avR) { avR.classList.add('burst'); setTimeout(() => avR.classList.remove('burst'), 680); }
  }
  else if ((t.includes('error') || t.includes('syntax error')) && filename && stageIndex >= 1) {
    markFile(filename, 'error');
    if (stageIndex < 2) addToPanel(fixBody, line);
  }
  else if (t.includes('running project') || t.includes('initial execution order')) {
    setStage('run');
    setScannerActive(true);
    const beam = document.getElementById('fspScanBeam');
    if (beam) beam.style.opacity = '0';
  }
  else if (t.includes('creating new branch') || t.includes('changes pushed to branch')) {
    setStage('push');
    setScannerActive(false);
    addToPanel(pushBody, line);
    updatePushViz(line);
  }
  else if (t.includes('report generated') || t.includes('project executed successfully')) {
    setStage('done');
    setScannerActive(false);
  }
  else {
    if (stageIndex === 0) addToPanel(cloneBody, line);
    else if (stageIndex === 1) { addToPanel(scanBody, line); if (filename) scanFile(filename); }
    else if (stageIndex === 2) {
      addToPanel(fixBody, line);
      if (filename && fileStateMap[filename] !== 'no-error') markFile(filename, 'fixed');
    }
    else if (stageIndex === 4) { addToPanel(pushBody, line); updatePushViz(line); }
  }
}

// ══════════════════════════════════════
// VIEW TRANSITION
// ══════════════════════════════════════
function transitionToAnalysis() {
  const doTransition = () => {
    clearAnalyzeLinkToken();
    document.getElementById('landingView').style.display = 'none';
    const av = document.getElementById('analysisView');
    av.style.display = 'block';
    initAnalysisRobot();
    initEditorBg(); // new
    
    // update header repo
    const avRepo = document.getElementById('avRepoInput');
    if (avRepo) avRepo.value = repoInput.value;
    
    setRobotMood('analysis', 'ENGAGING', 'Entering mission control mode.');
    try { gsap.from(av, { opacity: 0, y: 24, duration: 0.6 }); } catch(_){}
  };
  try {
  gsap.to(inputShell, { y: -130, scale: 0.6, opacity: 0, duration: 0.95, ease: 'power3.inOut' });
  gsap.to('#landingView', {
    opacity: 0, duration: 0.8, delay: 1.0,
    onComplete: doTransition,
  });
  } catch(e) { console.warn('GSAP transition failed, using instant switch:', e); doTransition(); }
}

// ══════════════════════════════════════
// ANALYZE
// ══════════════════════════════════════
function extractOwnerRepo(url) {
  try {
    const parts = new URL(url).pathname.split('/').filter(Boolean);
    return parts.length >= 2 ? `${parts[0]}/${parts[1].replace('.git', '')}` : null;
  } catch { return null; }
}

function showLandingError(msg) {
  let el = document.getElementById('landingError');
  if (!el) {
    el = document.createElement('div');
    el.id = 'landingError';
    el.style.cssText = 'color:#ff4d6d;font-size:13px;margin-top:10px;font-family:monospace;letter-spacing:0.5px;';
    const iz = document.getElementById('inputShell');
    if (iz) iz.insertAdjacentElement('afterend', el);
  }
  el.textContent = msg;
  setTimeout(() => { el.textContent = ''; }, 4000);
}

async function startAnalyze() {
  const repoUrl = repoInput.value.trim();
  if (!repoUrl) {
    try { gsap.to('.iz-inner', { x: 8, duration: 0.06, repeat: 5, yoyo: true }); } catch(_){}
    showLandingError('⚠ Please enter a GitHub repository URL.');
    return;
  }
  if (!repoUrl.startsWith('https://github.com/')) {
    showLandingError('❌ Only GitHub HTTPS URLs are supported. (https://github.com/...)');
    return;
  }

  analyzeBtn.disabled = true;
  setRobotMood('landing', 'ENGAGED', 'Launching analysis sequence...');
  if (robotWrap) robotWrap.classList.add('working');
  const captureSeq = playAnalyzeRobotCaptureSequence(repoUrl);
  stageIndex = -1;
  consoleEl.innerHTML = '';
  if (executionEl) executionEl.innerHTML = '';
  setScannerActive(false);
  resetRobotHud();
  // Reset file tree
  Object.keys(fileMap).forEach(k => delete fileMap[k]);
  Object.keys(fileStateMap).forEach(k => delete fileStateMap[k]);
  resetMiniWindow();
  const flist = document.getElementById('fspList');
  if (flist) flist.innerHTML = '<div class="fsp-placeholder" id="fspPlaceholder"><div class="fsp-ph-anim"></div><span>Waiting for repository clone...</span></div>';
  const beam = document.getElementById('fspScanBeam');
  if (beam) beam.style.opacity = '0';
  updateProgress(0);

  const ownerRepo = extractOwnerRepo(repoUrl);
  if (repoOwner) {
    const p = repoOwner.querySelector('p');
    if (p) p.textContent = ownerRepo || repoUrl;
  }

  syncGithubTree(repoUrl);

  try {
    const res = await fetch('/api/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ repo_url: repoUrl }),
    });
    if (!res.ok) { const e = await res.json(); throw new Error(e.error || 'Server error'); }
    const data = await res.json();
    await captureSeq;
    transitionToAnalysis();
    setTimeout(() => {
      if (jobIdEl) jobIdEl.textContent = `JOB: ${data.job_id.slice(0, 8).toUpperCase()}`;
      connectStream(data.job_id);
    }, 1300);
  } catch (err) {
    console.error('Analyze error:', err);
    clearAnalyzeLinkToken();
    showLandingError(`❌ ${err.message}`);
    appendLog(`❌ ${err.message}`);
    analyzeBtn.disabled = false;
  }
}

// ══════════════════════════════════════
// SSE STREAM
// ══════════════════════════════════════
function connectStream(jobId) {
  if (streamSource) streamSource.close();
  streamSource = new EventSource(`/api/jobs/${jobId}/stream`);

  streamSource.addEventListener('log', (e) => {
    const p = JSON.parse(e.data);
    appendLog(p.line);
    mapLogToStage(p.line);
  });

  streamSource.addEventListener('status', (e) => {
    const p = JSON.parse(e.data);
    if (p.status === 'running' && robotWrap) robotWrap.classList.add('working');
    if (p.status === 'completed') {
      setStage('done');
      setScannerActive(false);
      setRobotMood('landing', 'COMPLETE', 'Mission finished successfully.');
      setLottieBehavior(landingRobotAnim, 'done');
      if (robotWrap) robotWrap.classList.remove('working');
      analyzeBtn.disabled = false;
      streamSource.close();
    }
    if (p.status === 'failed') {
      appendLog(`❌ ${p.error || 'Run failed'}`);
      if (executionEl) {
        const div = document.createElement('div');
        div.className = 'line error';
        div.textContent = `❌ ${p.error || 'Run failed'}`;
        executionEl.appendChild(div);
      }
      setScannerActive(false);
      setRobotMood('analysis', 'ALERT', 'Execution failure detected.');
      setRobotMood('landing', 'ALERT', 'Mission encountered an error.');
      setLottieBehavior(landingRobotAnim, 'alert');
      setLottieBehavior(analysisRobotAnim, 'alert');
      if (robotWrap) robotWrap.classList.remove('working');
      analyzeBtn.disabled = false;
      streamSource.close();
    }
  });

  streamSource.onerror = () => {
    appendLog('⚠ Stream disconnected.');
    analyzeBtn.disabled = false;
    streamSource.close();
  };
}

// ══════════════════════════════════════
// EVENTS
// ══════════════════════════════════════
analyzeBtn && analyzeBtn.addEventListener('click', startAnalyze);
repoInput && repoInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') startAnalyze(); });