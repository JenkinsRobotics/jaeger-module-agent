// Keep the Cocoa application and embedded Python under the same bundle identity.
#import <Cocoa/Cocoa.h>
#include <dlfcn.h>
#include <stdlib.h>

static int fail(NSString *message) {
    NSLog(@"Jaeger Agent: %@", message);
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"Jaeger Agent could not start";
    alert.informativeText = message;
    [alert runModal];
    return 1;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        NSString *configPath = [bundle pathForResource:@"python-runtime" ofType:@"json"];
        NSData *data = configPath ? [NSData dataWithContentsOfFile:configPath] : nil;
        NSDictionary *config = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        NSString *boot = [bundle pathForResource:@"boot" ofType:@"py"];
        if (!config || !boot) return fail(@"Reinstall the desktop app: its Python runtime configuration is missing.");
        NSString *home = config[@"home"];
        NSString *library = config[@"library"];
        if (![home isKindOfClass:NSString.class] || ![library isKindOfClass:NSString.class])
            return fail(@"Reinstall the desktop app: its Python runtime configuration is invalid.");
        setenv("PYTHONHOME", home.fileSystemRepresentation, 1);
        unsetenv("__PYVENV_LAUNCHER__");
        // Do not exec Python.app: Launch Services must retain this executable.
        void *python = dlopen(library.fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL);
        if (!python) return fail([NSString stringWithFormat:@"Python could not load. Reinstall the desktop app after changing Python.\n%s", dlerror()]);
        int (*run)(int, char **) = dlsym(python, "Py_BytesMain");
        if (!run) return fail(@"The configured Python runtime has no embedding entry point.");
        char **args = calloc((size_t)argc + 2, sizeof(char *));
        if (!args) return fail(@"Not enough memory to start Python.");
        args[0] = argv[0];
        args[1] = (char *)boot.fileSystemRepresentation;
        for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
        int result = run(argc + 1, args);
        free(args);
        return result;
    }
}
