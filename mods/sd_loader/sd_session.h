#ifndef LUMEN_SD_SESSION_H
#define LUMEN_SD_SESSION_H

/* Optional Core service, obtained through service_get. The caller owns the
 * session until end(). All callbacks run in normal OSAL task context. */
#define SD_SESSION_SERVICE "sd.session.v1"
struct sd_session {
    int (*begin)(void);
    int (*valid)(void);
    void (*redraw)(void);
    int (*end)(void);
};
#endif
