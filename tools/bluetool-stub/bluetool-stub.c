/*
 * BlueTool stand-in for ios-sailfish (Pixel 1): bsd/dev/sailfish_bt.c already powered the
 * QCA6174 ROME Bluetooth core, loaded its firmware and set its BD_ADDR, so every request
 * from bluetoothd just succeeds. Installed over /usr/sbin/BlueTool on the phone (padded to
 * the original's size, tools/bluetool-stub/install.sh); the original is in the IPSW root.
 *
 * Adapted from ry-diffusion/Bergamota tools/bergamotanet/bluetool-stub.c, MIT License:
 *   Copyright (c) 2026 Moizes Sousa and the Bergamota contributors
 *   Copyright (c) 2026 dipa-studio (ios-sweet, the project Bergamota is forked from)
 *   Permission is hereby granted, free of charge, to any person obtaining a copy of this
 *   software and associated documentation files (the "Software"), to deal in the Software
 *   without restriction, including without limitation the rights to use, copy, modify, merge,
 *   publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
 *   to whom the Software is furnished to do so, subject to the following conditions: The above
 *   copyright notice and this permission notice shall be included in all copies or substantial
 *   portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
 * Changes: manufacturer answered as the integer Bluetooth company id 29 (Qualcomm), as the
 * stock iOS 16.7.16 BlueTool replies carry it; firmware name of this chip.
 */
#include <dispatch/dispatch.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <xpc/xpc.h>

#define SERVICE "com.apple.BlueTool"
#define LOGFILE "/private/var/tmp/bluetool-stub.log"

static FILE *logf;

static void
logline(const char *fmt, const char *arg)
{
	if (logf == NULL) {
		logf = fopen(LOGFILE, "a");
		if (logf == NULL) {
			return;
		}
		setvbuf(logf, NULL, _IOLBF, 0);
	}
	fprintf(logf, "%ld pid %d: ", (long)time(NULL), (int)getpid());
	fprintf(logf, fmt, arg ? arg : "");
	fputc('\n', logf);
}

static void
describe(const char *what, xpc_object_t o)
{
	char *d = xpc_copy_description(o);
	if (d != NULL) {
		logline("%s", what);
		logline("%s", d);
		free(d);
	}
}

/* the btaddress the caller sent (any of the plausible places), echoed back with the same type */
static xpc_object_t
find_btaddress(xpc_object_t msg)
{
	xpc_object_t v = xpc_dictionary_get_value(msg, "btaddress");
	if (v != NULL) {
		return v;
	}
	xpc_object_t args = xpc_dictionary_get_value(msg, "kMsgArgs");
	if (args != NULL && xpc_get_type(args) == XPC_TYPE_DICTIONARY) {
		return xpc_dictionary_get_value(args, "btaddress");
	}
	return NULL;
}

static void
handle_message(xpc_connection_t peer, xpc_object_t msg)
{
	if (xpc_get_type(msg) == XPC_TYPE_ERROR) {
		if (msg == XPC_ERROR_CONNECTION_INVALID) {
			logline("peer gone%s", "");
		}
		return;
	}
	if (xpc_get_type(msg) != XPC_TYPE_DICTIONARY) {
		return;
	}
	describe("request:", msg);
	xpc_object_t reply = xpc_dictionary_create_reply(msg);
	if (reply == NULL) {
		logline("no reply expected%s", "");
		return;
	}
	xpc_dictionary_set_int64(reply, "result", 0);
	xpc_dictionary_set_string(reply, "firmware", "btfw32.tlv");
	xpc_dictionary_set_string(reply, "output", "");
	xpc_dictionary_set_int64(reply, "manufacturer", 29);       /* Qualcomm */
	xpc_object_t addr = find_btaddress(msg);
	if (addr != NULL) {
		xpc_dictionary_set_value(reply, "btaddress", addr);
	}
	describe("reply:", reply);
	xpc_connection_send_message(peer, reply);
	xpc_release(reply);
}

int
main(int argc, char **argv)
{
	/* "BlueTool -R" from launchd serves; anything else (a person typing BlueTool -c ...) is a no-op */
	int serve = argc == 1;
	for (int i = 1; i < argc; i++) {
		if (strcmp(argv[i], "-R") == 0) {
			serve = 1;
		}
	}
	if (!serve) {
		fprintf(stderr, "BlueTool stub: the kernel owns the controller; the real BlueTool is in the IPSW root\n");
		return 0;
	}
	logline("stub starts, serving " SERVICE "%s", "");
	/* the SDK marks xpc_connection_create_mach_service unavailable on iOS; libxpc has it (the real BlueTool uses it) */
	xpc_connection_t (*create)(const char *, dispatch_queue_t, uint64_t) =
	    (xpc_connection_t (*)(const char *, dispatch_queue_t, uint64_t))dlsym(RTLD_DEFAULT,
	    "xpc_connection_create_mach_service");
	if (create == NULL) {
		logline("xpc_connection_create_mach_service not found%s", "");
		return 1;
	}
	xpc_connection_t listener = create(SERVICE, dispatch_get_main_queue(), XPC_CONNECTION_MACH_SERVICE_LISTENER);
	if (listener == NULL) {
		logline("cannot create the mach service listener%s", "");
		return 1;
	}
	xpc_connection_set_event_handler(listener, ^(xpc_object_t peer) {
		if (xpc_get_type(peer) != XPC_TYPE_CONNECTION) {
			return;
		}
		logline("connection%s", "");
		xpc_connection_t c = (xpc_connection_t)peer;
		xpc_connection_set_event_handler(c, ^(xpc_object_t msg) {
			handle_message(c, msg);
		});
		xpc_connection_resume(c);
	});
	xpc_connection_resume(listener);
	dispatch_main();
}
