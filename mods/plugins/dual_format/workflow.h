enum phase { IDLE, SCAN, BACKUP, CHECK_BACKUP, FORMAT_ONE, RESTORE,
             CHECK_RESTORE, FORMAT_TWO, DONE, FAILED };
enum error { OK, BUSY, MEDIA, INVENTORY, COPY, MISMATCH, OEM, TIMEOUT, KV };
/* Read-only to the verifier. Never resumed from SD or EEPROM. */
static struct diagnostics {
    u32 magic;
    volatile u32 phase, error, index, total, submitted, completed, verified;
    volatile u32 fast[2], ipc[2], result, fast_rc[2], ipc_rc[2];
} job = { .magic=0x314d4644 }; /* DFM1 */

static const struct sd_session *session;
static u32 expected_fast[2], expected_ipc[2], ticks;
static u64 mounts[2];

static int running(void) { return job.phase >= SCAN && job.phase <= FORMAT_TWO; }

static void advance(u32 phase)
{
    if (phase != FAILED) tree.index = job.index = ticks = 0;
    __atomic_thread_fence(__ATOMIC_RELEASE);
    job.phase = phase;
    session->redraw();
}

static void finish(u32 error)
{
    if (close_pair() && !error) error = COPY;
    if (session->end() && !error) error = KV;
    job.error = error;
    advance(error ? FAILED : DONE);
}

static int unchanged(u32 d)
{
    return ready(d) && mounts[d] && get_mount(d) == mounts[d] &&
           job.fast[d] == expected_fast[d] && job.ipc[d] == expected_ipc[d];
}

static int start(void)
{
    if (running()) return -1;
    if (session->begin()) {
        job.error = BUSY;
        job.phase = FAILED;
        return -1;
    }
    reset_tree();
    job.submitted = job.completed = job.verified = job.error = job.total = 0;
    for (u32 d = 0; d < 2; ++d) {
        expected_fast[d] = job.fast[d];
        expected_ipc[d] = job.ipc[d];
        mounts[d] = get_mount(d);
    }
    if (!live_view() || !from_first() || !unchanged(0) || !unchanged(1) || mounts[0] == mounts[1]) {
        finish(MEDIA);
        return -1;
    }
    advance(SCAN);
    return 0;
}

static void submit(u32 d)
{
    if (!session->valid() || !live_view() || !from_first() || !unchanged(0) || !unchanged(1) ||
        job.verified != d+1 || job.completed != d || job.submitted != d) {
        finish(MEDIA);
        return;
    }
    job.result = ~0u;
    job.submitted = d+1;
    advance(d ? FORMAT_TWO : FORMAT_ONE);
    if (!session->valid()) { finish(MEDIA); return; }
    request_format(d);
}

/* Only the OEM completion receiver publishes the result. The two mount
 * return probes are independent. Neither of these callbacks enters DFS. */
static void completed(u32 slot, u32 status)
{
    if (job.phase == FORMAT_ONE || job.phase == FORMAT_TWO) {
        u32 d = job.phase == FORMAT_TWO;
        job.result = slot != d || job.result != ~0u ? 1 : status;
        __atomic_thread_fence(__ATOMIC_RELEASE);
        job.completed = d+1;
    }
}

static void wait_for_card(u32 d)
{
    if (++ticks > 6000) { finish(TIMEOUT); return; }
    if (job.completed != d+1) return;
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (job.result) { finish(OEM); return; }
    if (!job.fast[d] || job.fast[d] == expected_fast[d] || job.ipc[d] == expected_ipc[d]) return;
    if (job.fast[d] != expected_fast[d]+1 || job.ipc[d] != expected_ipc[d]+1 ||
        job.fast_rc[d] || (job.ipc_rc[d] && job.ipc_rc[d] != 0xa007)) {
        finish(MEDIA);
        return;
    }
    if (!ready(d) || !ready(!d)) return;
    u64 m = get_mount(d);
    if (!m) return;
    u32 found = 0;
    if (!unchanged(!d) || m == mounts[!d] || find(m,ROOT_DIR,&found) || found) {
        finish(MEDIA);
        return;
    }
    expected_fast[d]++;
    expected_ipc[d]++;
    mounts[d] = m;
    if (d) finish(OK);
    else advance(RESTORE);
}

static void step(void)
{
    u32 phase = job.phase;
    if (!running()) return;
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    if (!session->valid() || !from_first()) { finish(MEDIA); return; }
    if (phase == FORMAT_ONE || phase == FORMAT_TWO) {
        wait_for_card(phase == FORMAT_TWO);
        return;
    }
    if (!unchanged(0) || !unchanged(1)) { finish(MEDIA); return; }
    if (phase == SCAN) {
        u32 i = tree.index++;
        if (tree.items[i].dir && directory(mounts[0],i,1)) { finish(INVENTORY); return; }
        job.total = tree.count;
        if (tree.index == tree.count) {
            if (!tree.core || !tree.list) finish(INVENTORY);
            else advance(BACKUP);
        }
        return;
    }
    int restore = phase == RESTORE || phase == CHECK_RESTORE;
    int verify = phase == CHECK_BACKUP || phase == CHECK_RESTORE;
    int rc = transfer(mounts[restore],mounts[!restore],verify,restore);
    job.index = tree.index;
    if (rc < 0) finish(verify ? MISMATCH : COPY);
    else if (rc > 0) {
        if (!verify) advance(phase+1);
        else {
            ++job.verified;
            submit(restore);
        }
    }
}
