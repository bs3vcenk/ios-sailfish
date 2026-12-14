/*
 * usb-reenum VID PID: ask macOS to re-enumerate a USB device.
 *
 * For the phone's USB Ethernet (0x1209 1) when the Mac's interface stays "inactive": after the Mac
 * slept, or took the interface down, it suspends the device, and when it resumes it the phone does
 * not announce the link again, so nothing answers at 192.168.7.2 although the device is listed.
 *
 *   cc -o usb-reenum tools/usb-reenum.c -framework IOKit -framework CoreFoundation
 *   ./usb-reenum 0x1209 1
 */
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <IOKit/IOCFPlugIn.h>
#include <IOKit/usb/IOUSBLib.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
	if (argc < 3)
		return 2;
	long vid = strtol(argv[1], NULL, 0), pid = strtol(argv[2], NULL, 0);
	CFMutableDictionaryRef m = IOServiceMatching(kIOUSBDeviceClassName);
	CFNumberRef v = CFNumberCreate(NULL, kCFNumberLongType, &vid), p = CFNumberCreate(NULL, kCFNumberLongType, &pid);
	CFDictionarySetValue(m, CFSTR(kUSBVendorID), v);
	CFDictionarySetValue(m, CFSTR(kUSBProductID), p);
	io_service_t dev = IOServiceGetMatchingService(kIOMainPortDefault, m);
	if (!dev) {
		printf("no such device\n");
		return 1;
	}
	IOCFPlugInInterface **plug = NULL;
	SInt32 score;
	kern_return_t kr = IOCreatePlugInInterfaceForService(dev, kIOUSBDeviceUserClientTypeID, kIOCFPlugInInterfaceID, &plug, &score);
	if (kr || !plug) {
		printf("plug-in: %#x\n", kr);
		return 1;
	}
	IOUSBDeviceInterface187 **d = NULL;
	(*plug)->QueryInterface(plug, CFUUIDGetUUIDBytes(kIOUSBDeviceInterfaceID187), (LPVOID *)&d);
	(*plug)->Release(plug);
	if (!d) {
		printf("no device interface\n");
		return 1;
	}
	kr = (*d)->USBDeviceOpenSeize(d);
	printf("open: %#x\n", kr);
	kr = (*d)->USBDeviceReEnumerate(d, 0);
	printf("re-enumerate: %#x\n", kr);
	(*d)->USBDeviceClose(d);
	(*d)->Release(d);
	return kr != 0;
}
