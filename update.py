import bpy
import os
import sys
import requests
import zipfile
import subprocess
from threading import Thread
import shutil
import asyncio
from . import glob_vars


def get_update_url():
    """Download URL of the latest release zip (resolved when the update starts)."""
    if glob_vars.update_test == True:
        return glob_vars.rbx_update_test_down_link
    if glob_vars.lts_zip_url:                      # the zip actually attached to the release
        return glob_vars.lts_zip_url
    if glob_vars.lts_ver is None or glob_vars.lts_title is None:
        return ""
    # Fallback (release file list unavailable): zip named after the release title
    return ("https://github.com/Gl2imm/RBX_Toolbox/releases/download/"
            + glob_vars.lts_ver + "/" + glob_vars.lts_title + ".zip")


def _addon_root_in_zip(zip_ref):
    """Folder inside the zip that holds the addon's __init__.py ('' = zip root).

    The zip's own folder name does not matter: its contents are installed into
    the folder this addon is installed in.
    """
    inits = [n for n in zip_ref.namelist() if n.replace("\\", "/").endswith("__init__.py")]
    roots = sorted({n.replace("\\", "/")[:-len("__init__.py")] for n in inits}, key=len)
    for root in roots:
        try:
            text = zip_ref.read(root + "__init__.py").decode("utf-8", "ignore")
        except KeyError:
            continue
        if "bl_info" in text or "def register" in text:
            return root
    return None


# Global variables to track the state of the operator
download_progress = 0
operator_state = "IDLE"  # States: IDLE, DOWNLOADING, INSTALLING, FINISHED, ERROR
error_message = ""
current_operator = None



def restart_blender(self):
    import subprocess, sys
    blender_exe = sys.argv[0]
    subprocess.Popen([blender_exe])
    bpy.ops.wm.quit_blender()


# This asynchronous method is invoked as a separate coroutine from the main thread
async def oauth_logout(context):
    """oAuth Logout"""
    need_restart_blender = False
    from .oauth.lib.oauth2_client import RbxOAuth2Client
    window_manager = context.window_manager
    rbx = window_manager.rbx
    oauth2_client = RbxOAuth2Client(rbx)

    if rbx.is_logged_in:
        await oauth2_client.logout()
        need_restart_blender = True
    print("Successfully logged out for update RBX Toolbox")
    return need_restart_blender





class RBX_INSTALL_UPDATE(bpy.types.Operator):
    bl_idname = "wm.install_update"
    bl_label = "Install Update"
    _timer = None
    restart_only: bpy.props.BoolProperty(default=False) # type: ignore

    # Add a property for the progress bar
    progress: bpy.props.FloatProperty(
        name="Progress",
        subtype="PERCENTAGE",
        soft_min=0,
        soft_max=100,
        precision=1,
    ) # type: ignore


    def execute(self, context):
        global operator_state, download_progress, error_message, current_operator

        # Only call restart Blender
        if self.restart_only:
            self.restart_blender()
            return {'FINISHED'}
        


        # Start the download in a separate thread
        if operator_state == "IDLE":

            # Run async function from sync context and Logout
            try:
                loop = asyncio.get_event_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
            need_restart_blender = loop.run_until_complete(oauth_logout(context))
            if need_restart_blender:
                glob_vars.need_restart_blender = need_restart_blender
                return {'FINISHED'}
            
            else:
                current_operator = self  # Store the operator instance
                operator_state = "DOWNLOADING"
                download_progress = 0
                error_message = ""
                self.download_thread = Thread(target=self.download_file)
                self.download_thread.start()
                context.window_manager.modal_handler_add(self)
                self._timer = context.window_manager.event_timer_add(0.1, window=context.window)
                return {'RUNNING_MODAL'}
        
        ### This is after addon installed and the button changes to Restart Blender
        elif operator_state == "FINISHED":
            # Restart Blender
            blender_exe = sys.argv[0]  # Get the Blender executable path
            subprocess.Popen([blender_exe])
            bpy.ops.wm.quit_blender()
            return {'FINISHED'}
        else:
            self.report({'ERROR'}, "Operator is already running.")
            return {'CANCELLED'}



    def download_file(self):
        """Download and install update from GitHub"""
        global operator_state, download_progress, error_message

        try:
            # Get the addon's directory
            addon_path = os.path.dirname(os.path.abspath(__file__))
            download_path = os.path.join(addon_path, "update.zip")

            update_url = get_update_url()
            if not update_url:
                raise RuntimeError("No update found on GitHub. Check your internet connection and restart Blender.")
            print("Downloading update...")
            print("Update URL: ", update_url)
            response = requests.get(update_url, stream=True, timeout=30)
            response.raise_for_status()  # Raise an error for bad status codes
            total_size = int(response.headers.get('content-length', 0))
            downloaded_size = 0

            with open(download_path, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:  # Filter out keep-alive chunks
                        f.write(chunk)
                        downloaded_size += len(chunk)
                        if total_size:
                            download_progress = (downloaded_size / total_size) * 100

                        # Update the progress property
                        self.progress = download_progress


            # Simulate installation after download
            operator_state = "INSTALLING"
            self.install_addon(download_path, addon_path)

        except Exception as e:
            operator_state = "ERROR"
            error_message = str(e)
            print("Download ERROR: ", error_message)



    def install_addon(self, download_path, addon_path):
        """Download and install update from GitHub"""
        global operator_state, error_message

        try:
            # Check the download BEFORE touching the installed addon: a wrong file
            # (not a zip / no addon inside) must leave the current version working.
            if not zipfile.is_zipfile(download_path):
                raise RuntimeError("The downloaded update is not a zip file. Nothing was changed.")
            with zipfile.ZipFile(download_path, 'r') as zip_ref:
                root = _addon_root_in_zip(zip_ref)
                if root is None:
                    raise RuntimeError("The downloaded zip does not contain the addon. Nothing was changed.")

                # Folders to preserve across updates (user-generated caches / downloads)
                preserved_dirs = {"rig_aepbr", glob_vars.rbx_import_main_folder}
                #Delete old add-on files (except update.zip)
                for filename in os.listdir(addon_path):
                    file_path = os.path.join(addon_path, filename)
                    if os.path.isfile(file_path) and filename != "update.zip":
                        os.remove(file_path)
                    elif os.path.isdir(file_path) and filename not in preserved_dirs:
                        shutil.rmtree(file_path)

                # Extract the addon folder's contents into THIS addon's folder, so a
                # differently named folder in the zip can't install a second copy.
                base = os.path.realpath(addon_path)
                for info in zip_ref.infolist():
                    name = info.filename.replace("\\", "/")
                    if not name.startswith(root) or name == root:
                        continue
                    target = os.path.realpath(os.path.join(addon_path, name[len(root):]))
                    if not target.startswith(base + os.sep):
                        continue                     # skip unsafe paths ("../")
                    if name.endswith("/"):
                        os.makedirs(target, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zip_ref.open(info) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)

            # Cleanup update.zip
            os.remove(download_path)

            # Mark installation as complete
            print("Update Installed! Successfully. Please restart Blender")
            operator_state = "FINISHED"

        except Exception as e:
            operator_state = "ERROR"
            error_message = str(e)
            print("Update ERROR: ", error_message)



    def modal(self, context, event):
        global operator_state, error_message, download_progress
        scene = context.scene


        if event.type == 'TIMER':
            # Redraw all regions of the UI type where your panel resides (e.g., 'VIEW_3D')
            for area in context.screen.areas:
                if area.type == 'VIEW_3D':  # Adjust if your panel is in a different area
                    area.tag_redraw()
        
        
        if operator_state == "ERROR":
            self.report({'ERROR'}, f"Error: {error_message}")
            return {'FINISHED'}

        if operator_state == "FINISHED":
            self.report({'INFO'}, "Installation finished. Please restart Blender.")
            return {'FINISHED'}

        # Continue running
        return {'PASS_THROUGH'}
    

    ### This is after addon installed and the button changes to Restart Blender
    def restart_blender(self):
        # Restart Blender
        blender_exe = sys.argv[0]  # Get the Blender executable path
        subprocess.Popen([blender_exe])
        bpy.ops.wm.quit_blender()
        return {'FINISHED'}


