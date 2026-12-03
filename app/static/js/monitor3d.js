/**
 * MDD AI Gateway — Interactive 3D WebGL Infrastructure World (Three.js)
 * Renders Users, Smart Router Core, Curved 3D Channel Pipes, and Provider Buildings.
 */
window.MDDMonitor3D = (() => {
    let scene, camera, renderer, controls, container;
    let animId = null;
    let dynamicGroup = null;
    let routerCoreMesh = null;
    let routerRingMesh = null;
    let particles = [];
    let warningRings = [];
    let interactiveMeshes = [];
    let autoRotate = false;
    let lastHash = '';
    const raycaster = new THREE.Raycaster();
    const mouse = new THREE.Vector2();
    let onHoverCb = null;
    let onSelectCb = null;

    const COLORS = {
        active: 0x10B981,
        standby: 0x3B82F6,
        isolated: 0xF59E0B,
        disabled: 0xEF4444,
        router: 0x0077FA,
        user: 0x54A9FF,
        gemini: 0x4285F4,
        groq: 0xF97316,
        openrouter: 0x8B5CF6,
    };

    function createLabelSprite(title, subtitle, accentHex, badgeText) {
        const canvas = document.createElement('canvas');
        canvas.width = 512;
        canvas.height = 148;
        const ctx = canvas.getContext('2d');

        // Glassmorphic dark card
        ctx.fillStyle = 'rgba(13, 17, 26, 0.92)';
        ctx.strokeStyle = accentHex;
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.roundRect(8, 8, 496, 132, 20);
        ctx.fill();
        ctx.stroke();

        // Top color accent strip
        ctx.fillStyle = accentHex;
        ctx.fillRect(24, 8, 120, 6);

        // Title
        ctx.fillStyle = '#FFFFFF';
        ctx.font = 'bold 34px Inter, sans-serif';
        ctx.fillText(title, 28, 58);

        // Subtitle
        ctx.fillStyle = '#94A3B8';
        ctx.font = '24px "JetBrains Mono", monospace';
        ctx.fillText(subtitle, 28, 102);

        // Right status pill
        if (badgeText) {
            ctx.fillStyle = accentHex;
            ctx.font = 'bold 24px "JetBrains Mono", monospace';
            const tw = ctx.measureText(badgeText).width;
            ctx.fillText(badgeText, 480 - tw, 58);
        }

        const tex = new THREE.CanvasTexture(canvas);
        tex.needsUpdate = true;
        const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false });
        const sprite = new THREE.Sprite(mat);
        sprite.scale.set(9.2, 2.65, 1);
        return sprite;
    }

    function createChannelTag(ch) {
        const canvas = document.createElement('canvas');
        canvas.width = 256;
        canvas.height = 72;
        const ctx = canvas.getContext('2d');
        const st = ch.state;
        const border = st === 'active' ? '#10B981' : (st === 'isolated' ? '#F59E0B' : (st === 'disabled' ? '#EF4444' : '#3B82F6'));
        const label = st === 'active' ? `#${ch.id} BUSY` : (st === 'isolated' ? `#${ch.id} ${ch.cooldown_rem_sec}s` : (st === 'disabled' ? `#${ch.id} STOP` : `#${ch.id}`));

        ctx.fillStyle = st === 'active' ? 'rgba(6, 40, 28, 0.94)' : (st === 'disabled' ? 'rgba(42, 14, 18, 0.92)' : 'rgba(13, 17, 26, 0.9)');
        ctx.strokeStyle = border;
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.roundRect(6, 6, 244, 60, 16);
        ctx.fill();
        ctx.stroke();

        ctx.fillStyle = '#FFFFFF';
        ctx.font = 'bold 26px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, 128, 37);

        const tex = new THREE.CanvasTexture(canvas);
        const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false }));
        sprite.scale.set(3.4, 0.95, 1);
        return sprite;
    }

    function init(el, { onHover, onSelect } = {}) {
        if (!el || typeof THREE === 'undefined') return;
        if (renderer && container === el) {
            onResize();
            return;
        }
        dispose();

        container = el;
        onHoverCb = onHover;
        onSelectCb = onSelect;

        const w = el.clientWidth || 960;
        const h = el.clientHeight || 620;

        scene = new THREE.Scene();
        scene.background = new THREE.Color(0x090C12);
        scene.fog = new THREE.FogExp2(0x090C12, 0.011);

        camera = new THREE.PerspectiveCamera(32, w / h, 0.1, 300);
        camera.position.set(-10, 23, 40);

        renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
        renderer.setSize(w, h);
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        el.innerHTML = '';
        el.appendChild(renderer.domElement);

        controls = new THREE.OrbitControls(camera, renderer.domElement);
        controls.enableDamping = true;
        controls.dampingFactor = 0.08;
        controls.enableRotate = false;
        controls.enablePan = true;
        controls.screenSpacePanning = true;
        controls.mouseButtons = {
            LEFT: THREE.MOUSE.PAN,
            MIDDLE: THREE.MOUSE.DOLLY,
            RIGHT: THREE.MOUSE.PAN,
        };
        controls.minDistance = 24;
        controls.maxDistance = 78;
        controls.target.set(1, 2.5, 0);

        // Lighting
        scene.add(new THREE.AmbientLight(0x94A3B8, 0.75));
        const dirLight = new THREE.DirectionalLight(0xFFFFFF, 1.1);
        dirLight.position.set(20, 35, 20);
        scene.add(dirLight);

        const coreLight = new THREE.PointLight(0x0077FA, 2.2, 45);
        coreLight.position.set(-4, 6, 0);
        scene.add(coreLight);

        // Cyber Blueprint Floor
        const grid = new THREE.GridHelper(90, 45, 0x1E293B, 0x131926);
        grid.position.y = 0;
        scene.add(grid);

        const floorPlane = new THREE.Mesh(
            new THREE.PlaneGeometry(90, 90),
            new THREE.MeshBasicMaterial({ color: 0x0B0F17, transparent: true, opacity: 0.85 })
        );
        floorPlane.rotation.x = -Math.PI / 2;
        floorPlane.position.y = -0.02;
        scene.add(floorPlane);

        // Radar Rings around Router Core
        [4.2, 6.8].forEach((rad, i) => {
            const ring = new THREE.Mesh(
                new THREE.RingGeometry(rad - 0.06, rad, 64),
                new THREE.MeshBasicMaterial({ color: 0x0077FA, transparent: true, opacity: i === 0 ? 0.45 : 0.2, side: THREE.DoubleSide })
            );
            ring.rotation.x = -Math.PI / 2;
            ring.position.set(-4, 0.03, 0);
            scene.add(ring);
        });

        dynamicGroup = new THREE.Group();
        scene.add(dynamicGroup);

        renderer.domElement.addEventListener('mousemove', handleMouseMove);
        renderer.domElement.addEventListener('click', handleClick);
        window.addEventListener('resize', onResize);

        animate();
    }

    function onResize() {
        if (!renderer || !container || !camera) return;
        const w = container.clientWidth || 960;
        const h = container.clientHeight || 620;
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
    }

    function setCameraPreset(preset) {
        if (!camera || !controls) return;
        if (preset === 'top') {
            camera.position.set(1, 56, 10);
            controls.target.set(1, 0, 0);
        } else {
            camera.position.set(-10, 23, 40);
            controls.target.set(1, 2.5, 0);
        }
        controls.update();
    }

    function setAutoRotate(enabled) {
        autoRotate = !!enabled;
        if (controls) {
            controls.autoRotate = autoRotate;
            controls.autoRotateSpeed = 0.85;
        }
    }

    function updateData(monitorData, stateFilter = 'all') {
        if (!scene || !dynamicGroup || !monitorData) return;
        const nodes = monitorData.nodes || [];
        const users = (monitorData.active_users || []).slice(0, 5);
        const hash = JSON.stringify({
            f: stateFilter,
            u: users.map(x => [x.user, x.requests]),
            n: nodes.map(x => [x.id, x.state, x.current_model, x.current_user, x.rpm_used]),
        });
        if (hash === lastHash) return;
        lastHash = hash;

        // Clear old dynamic meshes
        while (dynamicGroup.children.length) {
            dynamicGroup.remove(dynamicGroup.children[0]);
        }
        particles = [];
        warningRings = [];
        interactiveMeshes = [];

        // 1. Central Smart Router Core (-4, 0, 0)
        const ped = new THREE.Mesh(
            new THREE.CylinderGeometry(2.4, 2.9, 0.7, 8),
            new THREE.MeshStandardMaterial({ color: 0x151E30, metalness: 0.6, roughness: 0.35 })
        );
        ped.position.set(-4, 0.35, 0);
        dynamicGroup.add(ped);

        routerCoreMesh = new THREE.Mesh(
            new THREE.OctahedronGeometry(1.75, 0),
            new THREE.MeshStandardMaterial({
                color: 0x0077FA,
                emissive: 0x0055CC,
                emissiveIntensity: 0.7,
                metalness: 0.3,
                roughness: 0.2,
            })
        );
        routerCoreMesh.position.set(-4, 3.0, 0);
        routerCoreMesh.userData = { kind: 'router' };
        dynamicGroup.add(routerCoreMesh);
        interactiveMeshes.push(routerCoreMesh);

        routerRingMesh = new THREE.Mesh(
            new THREE.TorusGeometry(2.5, 0.08, 12, 48),
            new THREE.MeshBasicMaterial({ color: 0x54A9FF })
        );
        routerRingMesh.position.set(-4, 3.0, 0);
        routerRingMesh.rotation.x = Math.PI / 3;
        dynamicGroup.add(routerRingMesh);

        // 2. West District: Client / User Towers
        const uCount = users.length;
        users.forEach((u, idx) => {
            const z = (idx - (uCount - 1) / 2) * 6.5;
            const x = -20;
            const h = Math.min(6.2, 2.4 + Math.log10(Math.max(1, u.requests)) * 1.4);

            const base = new THREE.Mesh(
                new THREE.BoxGeometry(3.2, 0.35, 3.2),
                new THREE.MeshStandardMaterial({ color: 0x1E293B })
            );
            base.position.set(x, 0.18, z);
            dynamicGroup.add(base);

            const tower = new THREE.Mesh(
                new THREE.BoxGeometry(2.6, h, 2.6),
                new THREE.MeshStandardMaterial({ color: 0x18253E, emissive: 0x0B1E3D, emissiveIntensity: 0.55, roughness: 0.28 })
            );
            tower.position.set(x, h / 2 + 0.3, z);
            dynamicGroup.add(tower);

            const cap = new THREE.Mesh(
                new THREE.BoxGeometry(2.8, 0.28, 2.8),
                new THREE.MeshBasicMaterial({ color: COLORS.user })
            );
            cap.position.set(x, h + 0.45, z);
            dynamicGroup.add(cap);

            // Pipe: User -> Router
            const curve = new THREE.CatmullRomCurve3([
                new THREE.Vector3(x + 1.4, 1.2, z),
                new THREE.Vector3(-12, 2.2, z * 0.45),
                new THREE.Vector3(-6.0, 2.5, 0),
            ]);
            const tube = new THREE.Mesh(
                new THREE.TubeGeometry(curve, 24, 0.22, 10, false),
                new THREE.MeshStandardMaterial({ color: COLORS.user, emissive: COLORS.user, emissiveIntensity: 0.35, transparent: true, opacity: 0.72 })
            );
            dynamicGroup.add(tube);

            const pMesh = new THREE.Mesh(
                new THREE.SphereGeometry(0.32, 12, 12),
                new THREE.MeshBasicMaterial({ color: 0x93C5FD })
            );
            dynamicGroup.add(pMesh);
            particles.push({ mesh: pMesh, curve, t: (idx * 0.33) % 1, speed: 0.006 });
        });

        // 3. Group Channels by Provider -> East District Buildings
        const provGroups = {};
        for (const ch of nodes) {
            if (!provGroups[ch.provider]) provGroups[ch.provider] = [];
            provGroups[ch.provider].push(ch);
        }
        const provEntries = Object.entries(provGroups);
        const pCount = provEntries.length;

        provEntries.forEach(([provName, chList], pIdx) => {
            const bz = (pIdx - (pCount - 1) / 2) * 16.5;
            const bx = 20;
            // Provider Building Style + Rich Brand Signboard
            const activeCnt = chList.filter(c => c.state === 'active').length;
            const readyCnt = chList.filter(c => c.state === 'standby').length;
            const isoCnt = chList.filter(c => c.state === 'isolated').length;
            const stopCnt = chList.filter(c => c.state === 'disabled').length;

            const bld = buildProviderBuilding(provName, bx, bz, activeCnt, isoCnt, chList.length);
            bld.userData = { kind: 'provider', provider: provName };
            dynamicGroup.add(bld);
            interactiveMeshes.push(bld);

            const icon = provName.includes('Gemini') ? '✦' : (provName.includes('Groq') ? '⚡' : '❖');
            const brandHex = provName.includes('Gemini') ? '#4285F4' : (provName.includes('Groq') ? '#F97316' : '#8B5CF6');
            const statusHex = activeCnt > 0 ? '#10B981' : (isoCnt === chList.length ? '#F59E0B' : (stopCnt === chList.length ? '#EF4444' : brandHex));
            const labelY = provName.includes('Gemini') ? 17.5 : (provName.includes('Groq') ? 9.5 : 10.0);
            const sign = createLabelSprite(
                `${icon} ${provName}`,
                `Busy:${activeCnt} Ready:${readyCnt} Stop:${stopCnt + isoCnt}`,
                statusHex,
                activeCnt > 0 ? 'BUSY' : (stopCnt === chList.length ? 'STOPPED' : 'READY')
            );
            sign.position.set(bx, labelY, bz);
            dynamicGroup.add(sign);

            // 4. Curved 3D Channel Pipes: Router -> Provider Building
            const chCount = chList.length;
            chList.forEach((ch, cIdx) => {
                const dim = stateFilter !== 'all' && stateFilter !== ch.state;
                const spread = (cIdx - (chCount - 1) / 2) * (Math.min(1.8, 13.5 / Math.max(1, chCount)));
                const crestY = 1.6 + (cIdx % 3) * 1.15;

                const curve = new THREE.CatmullRomCurve3([
                    new THREE.Vector3(-2.0, 2.3, spread * 0.25),
                    new THREE.Vector3(5.0, crestY + 1.4, bz * 0.4 + spread * 0.8),
                    new THREE.Vector3(12.5, crestY + 0.7, bz + spread * 0.7),
                    new THREE.Vector3(bx - 3.2, 1.5 + (cIdx % 2) * 0.8, bz + spread * 0.45),
                ]);

                const colorHex = COLORS[ch.state] || COLORS.standby;
                const radius = ch.state === 'active' ? 0.34 : 0.24;
                const mat = new THREE.MeshStandardMaterial({
                    color: colorHex,
                    emissive: colorHex,
                    emissiveIntensity: ch.state === 'active' ? 0.9 : (ch.state === 'isolated' ? 0.5 : 0.22),
                    transparent: true,
                    opacity: dim ? 0.14 : (ch.state === 'disabled' ? 0.3 : 0.92),
                    roughness: 0.22,
                    metalness: 0.25,
                });
                const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 36, radius, 12, false), mat);
                tube.userData = { kind: 'channel', ch };
                dynamicGroup.add(tube);
                interactiveMeshes.push(tube);

                // Midpoint Valve Node (larger & glowing for crisp visibility & easy clicking)
                const midPt = curve.getPointAt(0.5);
                const valve = new THREE.Mesh(
                    new THREE.CylinderGeometry(ch.state === 'active' ? 0.58 : 0.48, ch.state === 'active' ? 0.58 : 0.48, 0.38, 16),
                    new THREE.MeshStandardMaterial({
                        color: colorHex,
                        emissive: colorHex,
                        emissiveIntensity: ch.state === 'active' ? 1.0 : 0.45,
                        transparent: true,
                        opacity: dim ? 0.2 : 0.98,
                    })
                );
                valve.position.copy(midPt);
                valve.userData = { kind: 'channel', ch };
                dynamicGroup.add(valve);
                interactiveMeshes.push(valve);

                // Floating Channel Status Tag (#ID BUSY / STOP / Cooldown)
                if (!dim) {
                    const chTag = createChannelTag(ch);
                    chTag.position.set(midPt.x, midPt.y + 1.25, midPt.z);
                    dynamicGroup.add(chTag);
                }

                // Animated Energy Spheres for Active Channels
                if (ch.state === 'active') {
                    const countP = Math.min(4, 1 + Math.floor((ch.rpm_used || 1) / 3));
                    for (let k = 0; k < countP; k++) {
                        const orb = new THREE.Mesh(
                            new THREE.SphereGeometry(0.42, 12, 12),
                            new THREE.MeshBasicMaterial({ color: 0x6EE7B7 })
                        );
                        dynamicGroup.add(orb);
                        particles.push({
                            mesh: orb,
                            curve,
                            t: (k / countP),
                            speed: 0.008 + Math.min(0.012, (ch.rpm_used || 1) * 0.001),
                        });
                    }
                }

                // Rotating Warning Ring on Isolated Pipes
                if (ch.state === 'isolated') {
                    const warn = new THREE.Mesh(
                        new THREE.TorusGeometry(0.78, 0.1, 10, 24),
                        new THREE.MeshBasicMaterial({ color: 0xF59E0B })
                    );
                    warn.position.copy(midPt);
                    dynamicGroup.add(warn);
                    warningRings.push(warn);
                }
            });
        });
    }

    function buildProviderBuilding(provName, x, z, activeCnt, isoCnt, totalCnt) {
        const group = new THREE.Group();
        group.position.set(x, 0, z);

        const brandColor = provName.includes('Gemini') ? COLORS.gemini : (provName.includes('Groq') ? COLORS.groq : COLORS.openrouter);
        const accent = activeCnt > 0 ? COLORS.active : (isoCnt === totalCnt && totalCnt > 0 ? COLORS.isolated : brandColor);
        const bodyMat = new THREE.MeshStandardMaterial({ color: 0x161E2E, metalness: 0.5, roughness: 0.3 });
        const trimMat = new THREE.MeshStandardMaterial({ color: 0x243047, metalness: 0.5, roughness: 0.35 });
        const glassMat = new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.88 });

        // Substantial Architectural Base Platform
        const base = new THREE.Mesh(new THREE.BoxGeometry(7.2, 0.6, 8.6), trimMat);
        base.position.y = 0.3;
        group.add(base);

        if (provName.includes('Gemini')) {
            // Grand Tiered Glass Skyscraper
            const t1 = new THREE.Mesh(new THREE.BoxGeometry(5.2, 7.8, 5.8), bodyMat);
            t1.position.y = 4.5;
            group.add(t1);
            const t2 = new THREE.Mesh(new THREE.BoxGeometry(3.6, 3.8, 3.8), bodyMat);
            t2.position.y = 10.2;
            group.add(t2);
            // Glowing Window Strips
            [2.2, 3.8, 5.4, 7.0, 9.6, 11.0].forEach((wy, wi) => {
                const wSize = wi < 4 ? [5.38, 0.32, 5.98] : [3.75, 0.28, 3.95];
                const strip = new THREE.Mesh(new THREE.BoxGeometry(...wSize), glassMat);
                strip.position.y = wy;
                group.add(strip);
            });
            // Tall Antenna + Beacon
            const ant = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 3.0, 8), new THREE.MeshBasicMaterial({ color: 0x64748B }));
            ant.position.y = 13.6;
            group.add(ant);
            const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.48, 14, 14), glassMat);
            beacon.position.y = 15.2;
            group.add(beacon);
        } else if (provName.includes('Groq')) {
            // High-Speed Industrial Twin-Turbine Reactor Facility
            const hall = new THREE.Mesh(new THREE.BoxGeometry(5.6, 4.2, 7.0), bodyMat);
            hall.position.y = 2.6;
            group.add(hall);
            [-1.9, 1.9].forEach(rz => {
                const cyl = new THREE.Mesh(new THREE.CylinderGeometry(1.45, 1.45, 6.2, 18), bodyMat);
                cyl.position.set(0, 3.6, rz);
                group.add(cyl);
                [3.0, 4.8, 6.4].forEach(ry => {
                    const cap = new THREE.Mesh(new THREE.TorusGeometry(1.48, 0.14, 10, 28), glassMat);
                    cap.rotation.x = Math.PI / 2;
                    cap.position.set(0, ry, rz);
                    group.add(cap);
                });
            });
        } else {
            // OpenRouter Multi-Wing Hexagonal Hub Complex
            const hub = new THREE.Mesh(new THREE.CylinderGeometry(3.6, 4.1, 5.4, 6), bodyMat);
            hub.position.y = 3.2;
            group.add(hub);
            [2.4, 4.0, 5.6].forEach(cy => {
                const ring = new THREE.Mesh(new THREE.CylinderGeometry(3.85, 3.85, 0.28, 6), glassMat);
                ring.position.y = cy;
                group.add(ring);
            });
            const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.5, 14, 14), glassMat);
            beacon.position.y = 7.0;
            group.add(beacon);
        }
        return group;
    }

    function pickObject(clientX, clientY) {
        if (!renderer || !camera) return null;
        const rect = renderer.domElement.getBoundingClientRect();
        mouse.x = ((clientX - rect.left) / rect.width) * 2 - 1;
        mouse.y = -((clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(mouse, camera);
        const hits = raycaster.intersectObjects(interactiveMeshes, true);
        for (const h of hits) {
            let obj = h.object;
            while (obj && (!obj.userData || !obj.userData.kind)) {
                obj = obj.parent;
            }
            if (obj && obj.userData && obj.userData.kind) {
                return obj.userData;
            }
        }
        return null;
    }

    function handleMouseMove(e) {
        const hit = pickObject(e.clientX, e.clientY);
        if (renderer && renderer.domElement) {
            renderer.domElement.style.cursor = hit ? 'pointer' : 'grab';
        }
        if (onHoverCb) {
            onHoverCb(hit, e.clientX, e.clientY);
        }
    }

    function handleClick(e) {
        const hit = pickObject(e.clientX, e.clientY);
        if (hit && onSelectCb) {
            onSelectCb(hit);
        }
    }

    function animate() {
        animId = requestAnimationFrame(animate);
        if (routerCoreMesh) {
            routerCoreMesh.rotation.y += 0.012;
        }
        if (routerRingMesh) {
            routerRingMesh.rotation.z += 0.015;
        }
        for (const p of particles) {
            p.t = (p.t + p.speed) % 1;
            p.mesh.position.copy(p.curve.getPointAt(p.t));
        }
        for (const w of warningRings) {
            w.rotation.y += 0.04;
            w.rotation.x += 0.02;
        }
        if (controls) controls.update();
        if (renderer && scene && camera) {
            renderer.render(scene, camera);
        }
    }

    function dispose() {
        if (animId) cancelAnimationFrame(animId);
        animId = null;
        window.removeEventListener('resize', onResize);
        if (renderer) {
            renderer.domElement?.removeEventListener('mousemove', handleMouseMove);
            renderer.domElement?.removeEventListener('click', handleClick);
            renderer.dispose();
        }
        renderer = null;
        scene = null;
        camera = null;
        controls = null;
        container = null;
        lastHash = '';
    }

    return { init, updateData, setCameraPreset, setAutoRotate, onResize, dispose };
})();
