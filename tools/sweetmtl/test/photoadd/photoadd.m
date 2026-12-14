/* photoadd FILE...: add image files to the phone's photo library through PhotoKit (a test helper). */
#import <Foundation/Foundation.h>
#import <Photos/Photos.h>
int main(int argc, char **argv)
{
	@autoreleasepool {
		int bad = 0;
		for (int i = 1; i < argc; i++) {
			NSURL *u = [NSURL fileURLWithPath:@(argv[i])];
			dispatch_semaphore_t s = dispatch_semaphore_create(0);
			__block BOOL done = NO;
			__block NSString *why = @"";
			[[PHPhotoLibrary sharedPhotoLibrary] performChanges:^{
				[PHAssetCreationRequest creationRequestForAssetFromImageAtFileURL:u];
			} completionHandler:^(BOOL ok, NSError *e) {
				done = ok;
				why = e.description ?: @"";
				dispatch_semaphore_signal(s);
			}];
			if (dispatch_semaphore_wait(s, dispatch_time(DISPATCH_TIME_NOW, 60 * NSEC_PER_SEC)) != 0)
				why = @"no answer in 60 s";
			printf("%s: %s %s\n", argv[i], done ? "added" : "FAILED", why.UTF8String);
			bad += !done;
		}
		return bad;
	}
}
