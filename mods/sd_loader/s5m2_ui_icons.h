/* Lumen line icons. Coordinates follow web/index.html's 24-unit symbols.
 * Expand lines into continuous contours so there is no mutation of the stock stroke
 * paint, cap, join or dash state. */
#ifndef S5M2_UI_ICONS_H
#define S5M2_UI_ICONS_H

static inline u32 ui_sixteenth(int n)
{
    return s5m2_f32_mul(s5m2_f32_from_i32(n),0x3d800000u);
}

static void ui_lines(struct s5m2_ui_state *ui, int x, int y, int size, u32 color,
                     const signed char *path)
{
    /* A separate quad per edge leaves tiny even/odd holes at the joins
     * on GC355. Share the two edge vertices at every bend instead. */
    int px[16], py[16], nx[16], ny[16];
    u8 segs[33];
    u32 pts[64];
    while (*path != -1) {
        int n = 0, radius = size*9/16;
        while (*path >= 0) {
            if (n == 16) return;
            px[n] = x*16 + *path++ * size*16/24;
            py[n] = y*16 + *path++ * size*16/24;
            if (n) {
                int dx = px[n]-px[n-1], dy = py[n]-py[n-1];
                int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy;
                int len = ax > ay ? ax + 3*ay/8 : ay + 3*ax/8;
                if (!len) continue;
                nx[n] = dy*radius/len;
                ny[n] = -dx*radius/len;
            }
            ++n;
        }
        if (*path == -2) ++path;
        if (n < 2) continue;
        int closed = px[0] == px[n-1] && py[0] == py[n-1];
        for (int i = 0; i < n; ++i) {
            int a = i ? i : closed ? n-1 : 1;
            int b = i+1 < n ? i+1 : closed ? 1 : n-1;
            int rr = radius*radius;
            int denom = rr + nx[a]*nx[b] + ny[a]*ny[b];
            if (denom < rr/2) denom = rr/2;
            int u = (nx[a]+nx[b])*rr/denom, v = (ny[a]+ny[b])*rr/denom;
            int j = 2*n-1-i;
            segs[i] = i ? 4 : 2;
            segs[j] = 4;
            pts[2*i] = ui_sixteenth(px[i]+u);
            pts[2*i+1] = ui_sixteenth(py[i]+v);
            pts[2*j] = ui_sixteenth(px[i]-u);
            pts[2*j+1] = ui_sixteenth(py[i]-v);
        }
        segs[2*n] = 0;
        ui_vg_draw_batched(ui,segs,2*n+1,pts,color);
    }
}

static void ui_icon(struct s5m2_ui_state *ui, u32 id, int cx, int cy, int size,
                    u32 color, u32 bg)
{
    int x = cx-size/2, y = cy-size/2, weight = (size+7)/14;
#define I(a) (((a)*size+12)/24)
#define LINE(...) do { static const signed char line[] = {__VA_ARGS__,-1}; ui_lines(ui,x,y,size,color,line); } while (0)
#define BOX(a,b,w,h,r) ui_vg_stroke_rrect(ui,x+I(a),y+I(b),I(w),I(h),I(r),weight,color)
#define RING(a,b,r) BOX((a)-(r),(b)-(r),2*(r),2*(r),r)
    switch (id) {
    case S5M2_ICON_BRAND:
    case S5M2_ICON_IRIS:
        if (id == S5M2_ICON_BRAND) {
            ui_vg_fill_rrect(ui,x,y,size,size,size/2,color);
            color = bg;
        } else RING(12,12,11);
        LINE(2,8,14,8, -2,10,2,16,12, -2,20,6,14,16,
             -2,22,16,10,16, -2,14,22,8,12, -2,4,18,10,8);
        if (id == S5M2_ICON_BRAND) {
            LINE(9,9,14,9,16,12,14,15,10,15,8,12,10,9);
            ui_vg_fill_rrect(ui,cx-I(3),cy-I(3),2*I(3),2*I(3),I(2),bg);
        }
        break;
    case S5M2_ICON_CAMERA:
        LINE(4,7,7,7,9,4,15,4,17,7,20,7,22,9,22,18,20,20,4,20,2,18,2,9,4,7);
        RING(12,13,5);
        break;
    case S5M2_ICON_DISPLAY:
        BOX(1,4,22,16,2);
        LINE(5,10,5,8,7,8,-2,19,14,19,16,17,16);
        break;
    case S5M2_ICON_GRID:
        BOX(2,2,8,8,2); BOX(14,2,8,8,2); BOX(2,14,8,8,2);
        LINE(14,18,22,18,-2,18,14,18,22);
        break;
    case S5M2_ICON_ADJUST:
        LINE(2,5,6,5,-2,10,5,22,5,-2,2,12,14,12,-2,18,12,22,12,
             -2,2,19,6,19,-2,10,19,22,19);
        RING(8,5,3); RING(16,12,3); RING(8,19,3);
        break;
    case S5M2_ICON_BASIC:
        LINE(12,2,22,7,12,12,2,7,12,2,-2,2,12,12,17,22,12,-2,2,17,12,22,22,17);
        break;
    case S5M2_ICON_CHIP:
        BOX(4,4,16,16,3); BOX(9,9,6,6,1);
        LINE(9,2,9,4,-2,15,2,15,4,-2,9,20,9,22,-2,15,20,15,22,
             -2,2,9,4,9,-2,2,15,4,15,-2,20,9,22,9,-2,20,15,22,15);
        break;
    case S5M2_ICON_SHIELD:
        LINE(12,2,16,4,20,5,20,12,19,16,16,20,12,22,8,20,5,16,4,12,4,5,8,4,12,2,
             -2,8,12,11,15,16,10);
        break;
    case S5M2_ICON_FLASH:
        LINE(15,2,4,14,11,14,9,22,20,10,13,10,15,2);
        break;
    case S5M2_ICON_SOUND:
        LINE(2,10,2,14,-2,6,6,6,18,-2,10,2,10,22,-2,14,8,14,16,-2,18,5,18,19,-2,22,10,22,14);
        break;
    case S5M2_ICON_TIMER:
        RING(12,14,9);
        LINE(12,9,12,14,15,16,-2,9,2,15,2,-2,12,2,12,5,-2,18,7,20,5);
        break;
    case S5M2_ICON_SPEED:
        LINE(4,19,2,14,3,9,6,6,10,4,14,4,18,6,21,9,22,14,20,19,4,19,-2,12,14,17,8);
        RING(12,14,2);
        break;
    case S5M2_ICON_LINK:
        LINE(10,13,13,15,16,14,21,9,22,6,21,3,18,2,15,3,12,6,
             -2,14,11,11,9,8,10,3,15,2,18,3,21,6,22,9,21,12,18);
        break;
    case S5M2_ICON_BURST:
        LINE(3,8,3,3,8,3,-2,16,3,21,3,21,8,-2,3,16,3,21,8,21,-2,16,21,21,21,21,16,
             -2,7,15,7,11,-2,12,15,12,7,-2,17,15,17,9);
        break;
    case S5M2_ICON_THEME:
        RING(12,12,10);
        for (int k = 0; k < 9; ++k) {
            static const u8 widths[] = {9,9,9,8,8,7,7,5,4};
            ui_vg_fill_rect(ui,cx-I(widths[k]),cy-I(k+1),I(widths[k]),I(k+1)-I(k),color);
            ui_vg_fill_rect(ui,cx-I(widths[k]),cy+I(k),I(widths[k]),I(k+1)-I(k),color);
        }
        break;
    case S5M2_ICON_CARD:
        LINE(4,21,4,8,10,2,20,2,20,21,4,21,-2,10,6,10,9,-2,13,6,13,9,-2,16,6,16,9);
        break;
    case S5M2_ICON_PULSE: LINE(2,12,7,12,10,3,14,21,18,12,22,12); break;
    case S5M2_ICON_RESET:
        LINE(3,4,3,10,9,10,-2,3,10,6,5,11,3,16,4,20,7,21,12,20,16,17,20,12,21,8,20,6,18);
        break;
    case S5M2_ICON_POWER:
        LINE(12,2,12,11,-2,17,5,20,8,21,13,20,17,16,21,12,22,8,21,4,17,3,13,4,8,7,5);
        break;
    case S5M2_ICON_LOCK: BOX(4,10,16,12,3); LINE(7,10,7,6,9,3,12,2,15,3,17,6,17,10,-2,12,14,12,17); break;
    case S5M2_ICON_COLOR: RING(12,8,6); RING(7,15,6); RING(17,15,6); break;
    case S5M2_ICON_VIDEO: BOX(1,5,15,14,3); LINE(16,10,22,6,22,18,16,14); break;
    case S5M2_ICON_BACK: LINE(10,5,3,12,10,19,-2,3,12,21,12); break;
    case S5M2_ICON_RIGHT: LINE(9,5,16,12,9,19); break;
    case S5M2_ICON_DOWN: LINE(5,9,12,16,19,9); break;
    case S5M2_ICON_CHECK: LINE(4,12,10,18,20,7); break;
    }
#undef RING
#undef BOX
#undef LINE
#undef I
}
#endif
