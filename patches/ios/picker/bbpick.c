/* bbpick.c -- native folder picker for the hybrid iOS build (installer track, deployment task D5).
 *
 * WHY: on Android the installer output sits in Download/BlackBeaconImport and the patched updater reads it directly. iOS has no shared Downloads folder: the only way
 * the app gets to a folder outside its sandbox is the system document picker, and the picker is native UIKit, which the game does not wrap (the strings in UnityFramework
 * are only a class-name list). So this small library adds it. It is loaded by the app at launch (an LC_LOAD_DYLIB added to the main binary by build_hybrid_ipa.py).
 *
 * NO C# <-> NATIVE CALLS: the first design had the patched GameUpdate.dll call bb_init / bb_open_picker / bb_state through DllImport("__Internal"). HybridCLR does not run P/Invoke
 * methods declared in a hot-update assembly here ("ExecutionEngineException: Method body is null", device log 2026-12-05; the metadata was correct). So the two sides only
 * talk through small files in Documents (= Application.persistentDataPath):
 *   BlackBeaconNeedFolder.txt   written by the patched DLL when the updater needs a folder: its text is "1" when the server-address bundle could not be found anywhere
 *                               (AddressBundleMissing: the folder must hold that bundle), "2" when the saved folder is missing or unusable (any usable folder will do, an empty one too).
 *                               This library polls for it
 *   BlackBeaconImport.path      written by this library: the folder the player picked, always ending in "/"; the DLL reads it (GameConfigs.GetImportFolder)
 *   BlackBeaconImport.bookmark  this library's own: the security-scoped bookmark that re-opens the picked folder at the next launch
 *
 * WHAT HAPPENS: at load (before Unity starts) the bookmark is re-opened and the path file rewritten, so the DLL finds the folder from the very first bundle load. If the DLL
 * then reports the address bundle missing, an alert "Select the folder that contains the installer files." with a "Select folder" button opens the system folder picker
 * (UIDocumentPickerViewController, public.folder, open mode = no copy: the files are several GB and are read in place through file://). After a pick:
 *   folder holds the address bundle -> alert "Folder saved. Close the game and open it again." + "Exit Game"   (the address bundle is read at boot, so this run still has the old one)
 *   folder usable, marker "2"       -> alert "Folder saved." + "OK": no restart is needed, the updater's startup gate re-checks the folder every frame and opens by itself
 *   folder is the game's own storage -> alert "This folder cannot be used ..." + "Select folder" (the app's Documents, Library, container or update folder: the updater deletes the
 *                                      files it imports from the picked folder, so it must never be able to reach the game's own files; D15 in docs/client-patches/dll/index.md)
 *   folder cannot be read           -> alert "unable to access files, please grant permission in settings app" + "Exit Game"
 *   folder has no address bundle    -> alert "unable to load patched address bundle" + "Exit Game"   (only when the marker said "1"; with "2" an empty folder is fine)
 *   picker cancelled                -> the first alert again.
 * iOS has no Settings switch for the picker: access is granted per folder through the picker itself; "denied" is the folder not being readable after the pick.
 *
 * No iOS SDK is needed or used: there are no #includes, the Objective-C runtime and the few libc functions are declared by hand and resolved by dyld at load time
 * (-undefined dynamic_lookup). Objective-C messages go through objc_msgSend cast to the exact C prototype of every call (arm64 passes variadic arguments differently, so the
 * variadic prototype must never be used). The alert button handlers are hand-made global blocks (a block literal with isa = _NSConcreteGlobalBlock). Built with the Android
 * NDK's clang + ld64.lld by ih30_build_picker.sh.
 */
typedef void *id;
typedef void *SEL;
typedef void *Class;
typedef unsigned long size_t;

extern Class objc_getClass(const char *name);
extern SEL sel_registerName(const char *name);
extern id objc_msgSend(void);
extern Class objc_allocateClassPair(Class super_, const char *name, size_t extra);
extern void objc_registerClassPair(Class cls);
extern signed char class_addMethod(Class cls, SEL name, void *imp, const char *types);
extern char *getenv(const char *name);
extern int snprintf(char *buf, size_t n, const char *fmt, ...);
extern int access(const char *path, int mode);
extern int unlink(const char *path);
extern void *fopen(const char *path, const char *mode);
extern int fputs(const char *s, void *fp);
extern int fclose(void *fp);
extern size_t strlen(const char *s);
extern int strncmp(const char *a, const char *b, size_t n);
extern int strcmp(const char *a, const char *b);
extern void exit(int code);
extern int usleep(unsigned usec);
extern int pthread_create(void **thread, const void *attr, void *(*fn)(void *), void *arg);
extern int pthread_detach(void *thread);
extern void *_NSConcreteGlobalBlock;

/* The file name of the one bundle that must be in the chosen folder: MD5Helper.ComputeHash("assets/product/common/gameconfigs.prefab") + ".ab" (the server address bundle). */
#define ADDRESS_BUNDLE "6712a05740da999dbb9427c4fbb05d64.ab"
/* access() mode bits: F_OK 0, R_OK 4 (same values on every Apple platform). */
#define F_OK_ 0
#define R_OK_ 4

/* debug state (read over Frida): 0 idle, 1 picker open, 2 folder saved, 3 cancelled, 4 folder cannot be read, 5 no address bundle in the folder, 6 the game's own storage. */
static volatile int g_state = 0;
/* 1 while the folder must hold the address bundle (the marker said "1"), 0 when any usable folder will do (the marker said "2"). */
static volatile int g_need_bundle = 1;
/* which alert the UI thread must show next (0 none, 1 pick prompt, 2 restart, 3 access error, 4 missing bundle, 5 the game's own storage, 6 saved without a restart) and the outcome of the last attempt (1 = presented). */
static volatile int g_want = 0;
static volatile int g_ui_result = 0;
/* the picked folder URL, retained for the whole run: releasing it would close the security scope and the files would become unreadable. */
static id g_url = 0;
/* the delegate object (instance of the class made at runtime below). */
static id g_delegate = 0;
/* "<HOME>/Documents": the same folder as Unity's Application.persistentDataPath on iOS. */
static char g_docs[1024];

/* ---- typed objc_msgSend wrappers: one per argument shape used below. ---- */
#define SELN(s) sel_registerName(s)
static id m0(id o, const char *s) { return ((id (*)(id, SEL))objc_msgSend)(o, SELN(s)); }
static id m1(id o, const char *s, id a) { return ((id (*)(id, SEL, id))objc_msgSend)(o, SELN(s), a); }
static id m2(id o, const char *s, id a, id b) { return ((id (*)(id, SEL, id, id))objc_msgSend)(o, SELN(s), a, b); }
static id m3(id o, const char *s, id a, id b, id c) { return ((id (*)(id, SEL, id, id, id))objc_msgSend)(o, SELN(s), a, b, c); }
static id m4(id o, const char *s, id a, id b, id c, id d) { return ((id (*)(id, SEL, id, id, id, id))objc_msgSend)(o, SELN(s), a, b, c, d); }
static id m5(id o, const char *s, id a, id b, id c, id d, id e) { return ((id (*)(id, SEL, id, id, id, id, id))objc_msgSend)(o, SELN(s), a, b, c, d, e); }
static signed char mb0(id o, const char *s) { return ((signed char (*)(id, SEL))objc_msgSend)(o, SELN(s)); }
static signed char mb2(id o, const char *s, id a, id b) { return ((signed char (*)(id, SEL, id, id))objc_msgSend)(o, SELN(s), a, b); }
static const char *mcs0(id o, const char *s) { return ((const char *(*)(id, SEL))objc_msgSend)(o, SELN(s)); }
static id mcs1(id o, const char *s, const char *a) { return ((id (*)(id, SEL, const char *))objc_msgSend)(o, SELN(s), a); }

static id nsstr(const char *c) { return mcs1(objc_getClass("NSString"), "stringWithUTF8String:", c); }

/* Builds "<docs>/<name>" into out. */
static void docs_path(char *out, size_t n, const char *name) { snprintf(out, n, "%s/%s", g_docs, name); }

/* Writes text to a file (replacing it); returns 1 on success. */
static int write_text(const char *path, const char *text)
{
    void *f = fopen(path, "w");
    if (!f) return 0;
    fputs(text, f);
    fclose(f);
    return 1;
}

/* Makes sure g_docs is set (HOME is the app container; Documents is where Unity's persistentDataPath points). */
static void init_docs(void)
{
    if (g_docs[0]) return;
    const char *home = getenv("HOME");
    snprintf(g_docs, sizeof g_docs, "%s/Documents", home ? home : "");
}

/* Forgets the chosen folder: the path file (what the updater reads) and the bookmark. */
static void forget_choice(void)
{
    char p[1100];
    docs_path(p, sizeof p, "BlackBeaconImport.path");
    unlink(p);
    docs_path(p, sizeof p, "BlackBeaconImport.bookmark");
    unlink(p);
}

/* Copies the path into out without trailing slashes and without the "/private" prefix (the same place is shown as /var/... and /private/var/...). */
static void norm_path(char *out, size_t n, const char *p)
{
    if (strncmp(p, "/private/", 9) == 0) p += 8;
    snprintf(out, n, "%s", p);
    size_t len = strlen(out);
    while (len > 1 && out[len - 1] == '/') out[--len] = 0;
}

/* 1 when the folder a is the same as b, inside b, or contains b (both normalised). */
static int related(const char *a, const char *b)
{
    size_t la = strlen(a), lb = strlen(b);
    if (la == 1) return 1;                                           /* "/" holds everything */
    if (la == lb && strcmp(a, b) == 0) return 1;
    if (lb > la && strncmp(b, a, la) == 0 && b[la] == '/') return 1;  /* a contains b */
    if (la > lb && strncmp(a, b, lb) == 0 && a[lb] == '/') return 1;  /* a is inside b */
    return 0;
}

/* 1 when the folder p is the game's own update folder, one inside it, or one that contains it (Documents, Library, the app container): the updater deletes the files it imports
 * from the picked folder, so such a folder must never be accepted. The update folder is <Documents>/Library/update, as in the DLL (LoadDll.s_UpdateDir). */
static int is_game_storage(const char *p)
{
    char a[1100], b[1200];
    norm_path(a, sizeof a, p);
    snprintf(b, sizeof b, "%s/Library/update", g_docs);
    char nb[1200];
    norm_path(nb, sizeof nb, b);
    return related(a, nb);
}

/* Checks that the folder p (no trailing slash needed) is readable, is not the game's own storage and (when need_bundle) holds the address bundle, and publishes its path for the updater.
 * Returns the state to report: 2 ok, 4 not readable, 5 address bundle missing, 6 the game's own storage. The path file is written only for state 2. */
static int apply_path(const char *p, int need_bundle)
{
    char path[1100], file[1200];
    if (!p || !p[0] || access(p, R_OK_) != 0) return 4;
    if (is_game_storage(p)) return 6;
    if (need_bundle) {
        snprintf(file, sizeof file, "%s/" ADDRESS_BUNDLE, p);
        if (access(file, F_OK_) != 0) return 5;
    }
    snprintf(file, sizeof file, "%s/", p);
    docs_path(path, sizeof path, "BlackBeaconImport.path");
    return write_text(path, file) ? 2 : 4;
}

/* Opens the scope of url (the picker's security-scoped URL), then applies its path (see apply_path). */
static int apply_url(id url, int need_bundle)
{
    mb0(url, "startAccessingSecurityScopedResource");
    return apply_path(mcs0(m0(url, "path"), "UTF8String"), need_bundle);
}

/* ---- alerts: the texts the player sees (English only, like the game's own error dialogs) ---- */
#define TXT_TITLE "Notice"
#define TXT_PICK "Select the folder that contains the installer files. Files the game needs are moved from it into the game and removed from the folder."
#define TXT_RESTART "Folder saved. Close the game and open it again."
#define TXT_SAVED "Folder saved."
#define BTN_OK "OK"
#define TXT_DENIED "unable to access files, please grant permission in settings app"
#define TXT_MISSING "unable to load patched address bundle"
#define TXT_UNSAFE "This folder cannot be used: it is the game's own storage, and files imported from the folder you select are deleted from it. Make a new, separate folder (for example in Files > On My iPad) and select that."
#define BTN_PICK "Select folder"
#define BTN_EXIT "Exit Game"   /* the same label as the game's own i18n 9 */

/* A global (non-capturing) block, written by hand: the layout the compiler emits for such a literal. BLOCK_IS_GLOBAL = 1 << 28. */
struct bb_block { void *isa; int flags; int reserved; void *invoke; void *descriptor; };
static struct { unsigned long reserved; unsigned long size; } g_block_desc = { 0, sizeof(struct bb_block) };

static void show_picker(void);
/* Button "Select folder": open the system folder picker. (UIAlertAction handlers run on the main thread.) */
static void on_pick_tap(void *block, id action) { show_picker(); }
/* Button "Exit Game": leave the app. */
static void on_exit_tap(void *block, id action) { exit(0); }
static struct bb_block g_blk_pick = { &_NSConcreteGlobalBlock, 1 << 28, 0, (void *)on_pick_tap, &g_block_desc };
static struct bb_block g_blk_exit = { &_NSConcreteGlobalBlock, 1 << 28, 0, (void *)on_exit_tap, &g_block_desc };

/* The view controller to present on: the root one, then whatever is presented on it (0 while the game's window does not exist yet). */
static id top_vc(void)
{
    id app = m0(objc_getClass("UIApplication"), "sharedApplication");
    id win = app ? m0(app, "keyWindow") : 0;
    if (!win && app) win = m0(m0(app, "windows"), "firstObject");
    id vc = win ? m0(win, "rootViewController") : 0;
    while (vc) { id next = m0(vc, "presentedViewController"); if (!next) break; vc = next; }
    return vc;
}

/* Presents a one-button alert; returns 1 when it was handed to UIKit. */
static int present_alert(const char *message, const char *button, struct bb_block *handler)
{
    id vc = top_vc();
    if (!vc) return 0;
    id alert = m3(objc_getClass("UIAlertController"), "alertControllerWithTitle:message:preferredStyle:", nsstr(TXT_TITLE), nsstr(message), (id)1 /* UIAlertControllerStyleAlert */);
    id act = m3(objc_getClass("UIAlertAction"), "actionWithTitle:style:handler:", nsstr(button), (id)0 /* UIAlertActionStyleDefault */, (id)handler);
    if (!alert || !act) return 0;
    m1(alert, "addAction:", act);
    m3(vc, "presentViewController:animated:completion:", alert, (id)1, 0);
    return 1;
}

/* Main thread: shows the alert for g_want (the delegate method showAlert:). */
static void show_alert(id self, SEL cmd, id arg)
{
    int ok = 0;
    switch (g_want) {
        case 1: ok = present_alert(TXT_PICK, BTN_PICK, &g_blk_pick); break;
        case 2: ok = present_alert(TXT_RESTART, BTN_EXIT, &g_blk_exit); break;
        case 3: ok = present_alert(TXT_DENIED, BTN_EXIT, &g_blk_exit); break;
        case 4: ok = present_alert(TXT_MISSING, BTN_EXIT, &g_blk_exit); break;
        case 5: ok = present_alert(TXT_UNSAFE, BTN_PICK, &g_blk_pick); break;
        case 6: ok = present_alert(TXT_SAVED, BTN_OK, 0); break;     /* no handler: the button only closes the alert */
        default: ok = 1; break;
    }
    g_ui_result = ok;
}

/* Delegate: the user picked a folder. Saves a bookmark (so the next launch can re-open it), then applies it and asks for the matching alert. */
static void did_pick(id self, SEL cmd, id picker, id urls)
{
    id url = m0(urls, "firstObject");
    if (!url) { g_state = 3; g_want = 1; return; }
    forget_choice();
    id nsErr = 0;
    id data = m4(url, "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:", 0, 0, 0, (id)&nsErr);
    int s = apply_url(url, g_need_bundle);
    if (s == 2) {
        char p[1100];
        docs_path(p, sizeof p, "BlackBeaconImport.bookmark");
        if (!data || !mb2(data, "writeToFile:atomically:", nsstr(p), (id)1)) s = 4;
    }
    if (s != 2) {
        char p[1100];
        docs_path(p, sizeof p, "BlackBeaconImport.path");
        unlink(p);
    }
    g_url = m0(url, "retain");
    g_state = s;
    g_want = (s == 2) ? (g_need_bundle ? 2 : 6) : (s == 4) ? 3 : (s == 6) ? 5 : 4;
}

/* Delegate: the user closed the picker without choosing: ask again. */
static void was_cancelled(id self, SEL cmd, id picker) { g_state = 3; g_want = 1; }

/* Main thread: presents the folder picker. */
static void show_picker(void)
{
    id vc = top_vc();
    if (!vc) { g_want = 1; return; }
    id types = m1(objc_getClass("NSArray"), "arrayWithObject:", nsstr("public.folder"));
    id picker = m2(m0(objc_getClass("UIDocumentPickerViewController"), "alloc"), "initWithDocumentTypes:inMode:", types, (id)1 /* UIDocumentPickerModeOpen */);
    if (!picker) { g_state = 4; g_want = 3; return; }
    m1(picker, "setDelegate:", g_delegate);
    m3(vc, "presentViewController:animated:completion:", picker, (id)1, 0);
    g_state = 1;
}

/* Creates the delegate class and its single instance, once. */
static void make_delegate(void)
{
    if (g_delegate) return;
    Class cls = objc_allocateClassPair(objc_getClass("NSObject"), "BBPickDelegate", 0);
    if (!cls) return;
    class_addMethod(cls, SELN("documentPicker:didPickDocumentsAtURLs:"), (void *)did_pick, "v@:@@");
    class_addMethod(cls, SELN("documentPickerWasCancelled:"), (void *)was_cancelled, "v@:@");
    class_addMethod(cls, SELN("showAlert:"), (void *)show_alert, "v@:@");
    objc_registerClassPair(cls);
    g_delegate = m0(m0(cls, "alloc"), "init");
}

/* Re-opens the folder chosen in an earlier run. First the bookmark (keeps a folder outside the app's sandbox reachable). On the 2026-12-06 iPad (iOS 14.5, jailbroken, AWS-signed
 * build) NSURL could not resolve ANY bookmark, not even one of the app's own Documents folder (NSCocoaErrorDomain 257, every option), so when the bookmark fails the path file
 * saved at the pick is tried as it is: a folder inside the app's own container ("On My iPad > Black Beacon" in Files) needs no bookmark. Only when neither works the choice is
 * forgotten (the first alert follows). */
static void restore_choice(void)
{
    char bm[1100], pf[1100], saved[1100];
    docs_path(bm, sizeof bm, "BlackBeaconImport.bookmark");
    docs_path(pf, sizeof pf, "BlackBeaconImport.path");
    saved[0] = 0;
    id txt = m1(objc_getClass("NSString"), "stringWithContentsOfFile:", nsstr(pf));
    if (txt) { const char *t = mcs0(txt, "UTF8String"); if (t) snprintf(saved, sizeof saved, "%s", t); }
    size_t n = strlen(saved);
    while (n > 1 && saved[n - 1] == '/') saved[--n] = 0;
    id data = m1(objc_getClass("NSData"), "dataWithContentsOfFile:", nsstr(bm));
    if (data) {
        signed char stale = 0;
        id nsErr = 0;
        id url = m5(objc_getClass("NSURL"), "URLByResolvingBookmarkData:options:relativeToURL:bookmarkDataIsStale:error:", data, 0, 0, (id)&stale, (id)&nsErr);
        if (url && apply_url(url, 0) == 2) {
            g_url = m0(url, "retain");
            if (stale) {
                id fresh = m4(url, "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:", 0, 0, 0, (id)&nsErr);
                if (fresh) mb2(fresh, "writeToFile:atomically:", nsstr(bm), (id)1);
            }
            return;
        }
    }
    if (saved[0] && apply_path(saved, 0) == 2) return;
    forget_choice();
}

/* Background thread, for the whole run: waits for the DLL's marker file, then (and whenever g_want is set) gets the alert shown on the main thread, retrying until UIKit has a
 * window to present on. A short pause before every alert lets a dismissing picker finish first (presenting during its dismissal is ignored by UIKit). */
static void *ui_thread(void *arg)
{
    char marker[1100];
    docs_path(marker, sizeof marker, "BlackBeaconNeedFolder.txt");
    for (;;) {
        usleep(500000);
        if (!g_want && access(marker, F_OK_) == 0) {
            /* the marker's text says what the folder must hold: "1" the address bundle, anything else (the DLL writes "2") only to be usable */
            id txt = m1(objc_getClass("NSString"), "stringWithContentsOfFile:", nsstr(marker));
            const char *t = txt ? mcs0(txt, "UTF8String") : 0;
            g_need_bundle = (t && t[0] == '2') ? 0 : 1;
            unlink(marker);
            g_want = 1;
        }
        if (!g_want) continue;
        usleep(1000000);
        g_ui_result = 0;
        ((void (*)(id, SEL, SEL, id, long))objc_msgSend)(g_delegate, SELN("performSelectorOnMainThread:withObject:waitUntilDone:"), SELN("showAlert:"), 0, 1);
        if (g_ui_result == 1) g_want = 0;
    }
    return 0;
}

/* Runs when dyld loads the library, before Unity starts: re-open the saved folder (so the DLL finds it from its first bundle load) and start the UI thread. */
__attribute__((constructor)) static void bb_load(void)
{
    init_docs();
    make_delegate();
    restore_choice();
    void *tid = 0;
    if (g_delegate && pthread_create(&tid, 0, ui_thread, 0) == 0) pthread_detach(tid);
}

/* Debug entry points (Frida): the state described next to g_state, and a way to force the first alert. */
int bb_state(void) { return g_state; }
void bb_open_picker(void) { g_want = 1; }
