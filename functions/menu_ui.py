import traceback
import bpy
import os
import glob
import bmesh
from .. import glob_vars
from ..glob_vars import addon_path
from . import menu_pie
from . import attach_parent
from .. import update
from .. import update_aepbr
from .. import props



from .. import addon_version, addon_label
#clean public lib, pycache and imports folder
#set debug to false



def get_aepbr_cur_ver():
    rbx_aepbr_fldr_path = os.path.join(addon_path, glob_vars.rbx_aepbr_fldr)
    try:
        rbx_aepbr_blend = os.listdir(rbx_aepbr_fldr_path)[0]
        rbx_aepbr_filename = rbx_aepbr_blend.split(".bl")[0]    #split away .blend extension
        aepbr_cur_ver = rbx_aepbr_filename.split("v.")[1]
    except:
        aepbr_cur_ver = "0" #leave it at 0, will not trigger error during update of AEPBR
    return aepbr_cur_ver


####################################
# Terms of Use Operator (Import Beta)
####################################
class RBX_OT_terms_of_use(bpy.types.Operator):
    """Terms of Use for Import (Beta)"""
    bl_idname = "object.rbx_terms_of_use"
    bl_label = "Terms of Use"
    bl_options = {'REGISTER', 'INTERNAL'}

    action: bpy.props.StringProperty(default="SHOW") # type: ignore

    def invoke(self, context, event):
        if self.action == "ACCEPT":
            prefs = context.preferences.addons[glob_vars.ADDON_ID].preferences
            prefs.accepted_terms_of_use = True
            bpy.ops.wm.save_userpref()
            self.report({'INFO'}, "Terms of Use accepted.")
            return {'FINISHED'}
        elif self.action == "DECLINE":
            self.report({'WARNING'}, "Terms of Use declined.")
            return {'CANCELLED'}
        # SHOW: open the dialog
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        layout = self.layout

        # Agreement section
        box = layout.box()
        box.label(text="Agreement:", icon='BOOKMARKS')
        col = box.column(align=True)
        col.label(text="By using this tool, you agree that anything you")
        col.label(text="download is strictly for your personal use, reference,")
        col.label(text="and research purposes only. You hereby make a")
        col.label(text="completely serious, legally-binding-in-spirit Pinky")
        col.label(text="Promise not to reupload, redistribute, resell, or claim")
        col.label(text="the downloaded content as your own.")

        layout.separator()

        # Warning section
        box = layout.box()
        box.alert = True
        box.label(text="WARNING!", icon='ERROR')
        col = box.column(align=True)
        col.label(text="Roblox is actively tracking asset access and related")
        col.label(text="activity. This includes hashes, device information, IP")
        col.label(text="addresses, and usage patterns. They can technically")
        col.label(text="pinpoint the source of misuse. Abuse of this tool may")
        col.label(text="result in account suspension, termination, or further")
        col.label(text="action. Use responsibly.")

    def execute(self, context):
        # "OK" button on the dialog acts as Accept
        prefs = context.preferences.addons[glob_vars.ADDON_ID].preferences
        prefs.accepted_terms_of_use = True
        bpy.ops.wm.save_userpref()
        self.report({'INFO'}, "Terms of Use accepted.")
        return {'FINISHED'}


    #PANEL UI
####################################
class TOOLBOX_MENU(bpy.types.Panel):
    # Empty on purpose -- draw_header() paints the title instead, so it can be
    # a click target. Blender draws bl_label after the header widgets, so a
    # non-empty one here would show the title twice.
    bl_label = ""
    bl_idname = "RBX_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "RBX Tools"


    def draw_header(self, context):
        row = self.layout.row(align=True)
        try:
            from ..func_import_v2.readers import mesh_reader_v2
        except Exception:
            row.label(text=addon_label)
            return
        # emboss=False makes the operator indistinguishable from the label it
        # replaces. Clicking the title no longer collapses the panel -- the
        # disclosure triangle and the empty header space still do.
        row.operator(mesh_reader_v2.RBX_OT_BestFeatureUnlock.bl_idname,
                     text=addon_label, emboss=False)


    def draw_roblox_auth(self, context, layout, rbx):
        box = layout.box()
        rbx_installed_dependencies = False

        # 2. Dependency Installation
        from ..oauth.lib import install_dependencies  # Local import
        if not rbx.is_finished_installing_dependencies:
            box.row().label(
                text=f"This plugin requires installation of",
                icon="INFO",
            )
            box.row().label(
                text=f"dependencies the first time it is run.",
            )
            if rbx.is_installing_dependencies:
                box.row().prop(rbx, "dep_install_progress", text="Installing...", slider=True)
                box.row().label(text="Please keep Blender open", icon="INFO")
                box.row().label(text="until it finishes.", icon="BLANK1")
            else:
                box.row().operator(
                    install_dependencies.RBX_OT_install_dependencies.bl_idname,
                    text="Install Dependencies",
                )
            #return
        else:
            rbx_installed_dependencies = True

        if rbx.needs_restart:
            box.row().label(text="Installation complete!", icon="CHECKMARK")
            box.alert = True  # 🔴 Makes the button red
            box.operator("wm.install_update", text="Restart Blender").restart_only = True
            #layout.row().label(text="Restart Blender to continue.")
            #return

        if rbx_installed_dependencies == True and not rbx.needs_restart:
            # 3. Load Creator Details (if not done)
            # Blender does not provide an API for us to hook into to read the creator details when
            # the plugin loads. Instead, we will fetch this information on the first draw of the
            # main panel
            if not rbx.has_called_load_creator:
                from ..oauth.lib import creator_details  # Local import
                creator_details.load_creator_details(
                    context.window_manager, context.preferences)

            # 4. Main UI Content: Login or Creator/Upload sections
            if not rbx.is_logged_in:
                # Login UI Section
                from ..oauth.lib import oauth2_login_operators  # Local import

                button_text_login = "Logging in..." if rbx.is_processing_login_or_logout else "Log in"
                box.row().operator(
                    oauth2_login_operators.RBX_OT_oauth2_login.bl_idname, text=button_text_login)

                # This cancel button renders for logins requiring the browser, but not for automatic logins via refreshing a remembered token
                if bpy.ops.rbx.oauth2_cancel_login.poll():  # poll() is a classmethod of the operator
                    box.row().operator(oauth2_login_operators.RBX_OT_oauth2_cancel_login.bl_idname)
            else:
                # Logged In State: Creator Section

                _uid = None
                try:
                    _uid = glob_vars.get_login_info().get("user_id")
                except Exception:
                    pass

                # Schedule the supporter game-pass check (displayed in its own box below)
                try:
                    from ..oauth.lib import supporter_status
                    if _uid:
                        supporter_status.schedule_fetch(_uid)
                except Exception:
                    pass

                # Avatar thumbnail — schedule fetch once, display when ready
                try:
                    from ..oauth.lib import user_thumbnail
                    if _uid:
                        user_thumbnail.schedule_fetch(_uid)
                    _icon_id = user_thumbnail.get_icon_id()
                    if _icon_id:
                        # Scale the avatar to ~51% of the panel width.
                        # template_icon size ~= scale * (20 * ui_scale) px.
                        icon_scale = 3.0
                        try:
                            ui_scale = context.preferences.system.ui_scale
                            region_width = context.region.width
                            if region_width:
                                icon_scale = max(3.0, min(100.0, (region_width - 20) / (20.0 * ui_scale) * 0.506))
                        except Exception:
                            pass
                        avatar_row = box.row()
                        avatar_row.alignment = 'CENTER'
                        avatar_row.template_icon(_icon_id, scale=icon_scale)
                        box.separator(type='LINE')
                except Exception:
                    pass

                top_row_creator = box.row(align=True)
                top_row_creator.alignment = 'CENTER'
                try:
                    from ..oauth.lib.oauth2_client import RbxOAuth2Client  # Local import
                    oauth2_client = RbxOAuth2Client(rbx)  # rbx is already defined
                    top_row_creator.label(text=f"Hello, {rbx.name}!")
                except Exception as exception:
                    self.report(
                        {"ERROR"}, f"Failed to display user name: {str(exception)}\n{traceback.format_exc()}")
                    top_row_creator.label(
                        text="Hello, User (Error)", icon="ERROR")  # Fallback

                from ..oauth.lib import oauth2_login_operators  # Local import
                button_text_logout = "Working..." if rbx.is_processing_login_or_logout else "Log out"
                logout_row = box.row()
                logout_row.alignment = 'RIGHT'
                logout_row.operator(
                    oauth2_login_operators.RBX_OT_oauth2_logout.bl_idname, text=button_text_logout)


    def draw(self, context):
        layout = self.layout
        scene = context.scene
        rbx_prefs = scene.rbx_prefs

        #print(glob_vars.get_login_info())
        ######## Update Notifier ########
        #print("lts_ver: ", glob_vars.lts_ver)
        #print("addon_version: ", addon_version)
        if glob_vars.lts_ver is not None:
            if glob_vars.is_newer_version(glob_vars.lts_ver, addon_version):
                box = layout.box()
                box.label(text = "Update Available: " + glob_vars.lts_ver)
                box.operator('object.url_handler', text = "Release Notes " + glob_vars.lts_ver, icon='DOCUMENTS').rbx_link = "update"
                if update.operator_state == "IDLE" and not glob_vars.need_restart_blender:
                    box.operator("wm.install_update", text="Install Update", icon='IMPORT')
                    '''elif update.operator_state == "DOWNLOADING":
                    box.label(text=f"Downloading... {update.download_progress:.2f}%")'''
                elif update.operator_state == "DOWNLOADING":
                    # Display the progress bar
                    box.prop(update.current_operator, "progress", text="Downloading", slider=True)
                elif update.operator_state == "INSTALLING":
                    box.label(text="Installing...")
                elif update.operator_state == "FINISHED":
                    box = layout.box()
                    box.alert = True  # 🔴 Makes the button red
                    box.operator("wm.install_update", text="Restart Blender")
                elif update.operator_state == "ERROR":
                    box = layout.box()
                    box.alert = True  # 🔴 Makes the button red
                    box.label(text=f"Error: {update.error_message}", icon='ERROR')
                if glob_vars.need_restart_blender:
                    box.row().label(text="Logging out complete!", icon="CHECKMARK")
                    box.alert = True  # 🔴 Makes the button red
                    box.operator("wm.install_update", text="Restart Blender").restart_only = True





        ######## Best Feature ########
        # Hidden until the panel title has been clicked ten times. The unlock is
        # session-only, so this box is gone again after a Blender restart.
        try:
            from ..func_import_v2.readers import mesh_reader_v2
            if mesh_reader_v2.is_unlocked():
                box = layout.box()
                # No text= override: the operator's bl_label is already
                # "Play <GAME_NAME>", so the button tracks the game name.
                box.operator(mesh_reader_v2.RBX_OT_BestFeature.bl_idname,
                             icon='PLAY')
                box.label(text="Takes over the viewport.")
                box.label(text="Esc puts it all back.")
        except Exception:
            pass


        ######## oAuth Login ########
        row = layout.row()
        row.label(text = "Roblox Authorization", icon= "USER")
        eye_icon = 'HIDE_OFF' if context.scene.show_auth_box else 'HIDE_ON'
        eye_sub = row.row()
        eye_sub.alignment = 'RIGHT'
        eye_sub.prop(context.scene, 'show_auth_box', icon=eye_icon, icon_only=True, emboss=False)

        rbx = getattr(context.window_manager, 'rbx', None)
        if rbx is None:
            layout.box().row().label(text="OAuth module failed to load. Check Blender console for errors.", icon="ERROR")
            return

        if context.scene.show_auth_box:
            self.draw_roblox_auth(context, layout, rbx)

            # Supporter tier — its own box below the avatar details, only when a tip game pass is owned
            try:
                from ..oauth.lib import supporter_status
                _tier = supporter_status.get_tier()
                if rbx.is_logged_in and _tier:
                    sup_box = layout.box()
                    sup_head = sup_box.row()
                    sup_head.alignment = 'CENTER'
                    sup_head.label(text="RBXToolbox Supporter", icon="FUND")
                    sup_box.label(text=f"Tier: {_tier}")
            except Exception:
                pass





        ######### Readme ###########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_readme else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_readme', icon=icon, icon_only=True)
        row.label(text = "Readme", icon= "ASSET_MANAGER")
        # some data on the subpanel
        if context.scene.subpanel_readme:
            box = layout.box()
            box.operator('object.url_handler', text = "Read Instructions, Credits", icon='ARMATURE_DATA').rbx_link = "Credits and Instructions"
            box.operator('object.url_handler', text = "Read Version Log", icon='CON_ARMATURE').rbx_link = "Version_log" 
            
            
            box = layout.box()
            box.label(text = 'R15 rigs are taken from here:')
            box.operator('object.url_handler', text = "Roblox Github", icon='URL').rbx_link = "rbx github"
            box.label(text = 'R6 Rig taken from here:')
            box.operator('object.url_handler', text = "Nuke Youtube", icon='URL').rbx_link = "rbx nuke"
            box.label(text = 'You can see here how to link')
            box.label(text = 'texture to R6 rig')
            
            '''
            if rbx_assets_set != 1:
                box.label(text = "To unlock additional features")
                box.label(text = "Specify folder with UGC")
                box.label(text = "blend file 'Bounds.blend'")
            row = layout.row()
            box.prop(addon_assets, rbx_folder)
            if rbx_assets_set == 1:
                box.label(text = "'Bounds.blend' linked to addon")
            if rbx_assets_set == 2:
                box.label(text = "'Bounds.blend' not found")
            '''





        ######### HDRI ###########
        # subpanel
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_hdri else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_hdri', icon=icon, icon_only=True)
        row.label(text = "HDRI & Templates", icon= "WORLD")
        # some data on the subpanel
        if context.scene.subpanel_hdri:
            box = layout.box()
            box.label(text = "Blender built-in HDRIs", icon ='NODE_MATERIAL')
            box.prop(rbx_prefs, 'rbx_hdri_enum')
            split = box.split(factor = 0.5)
            col = split.column(align = True)
            col.label(text = "")
            split.operator("object.rbx_button_hdrifull", text = "Set as HDRI").rbx_hdri = 'hdri'
            try:
                wrld = bpy.context.scene.world.name
            except:
                pass
            else:
                box.label(text='** Current World Controls: **')
                wrld_0 = bpy.data.worlds[wrld].node_tree.nodes['Background'].inputs['Strength']
                wrld_1 = None
                if wrld == 'HDRI':
                    wrld_1 = bpy.data.worlds[wrld].node_tree.nodes['Mapping'].inputs['Rotation'] 
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Brightness:')
                split.prop(wrld_0, "default_value", text = "")
                if wrld == 'HDRI':
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Rotationn:')
                    split.prop(wrld_1, "default_value", text = "") 
                    
                    
            #### Set Sky ####  
            box = layout.box()      
            box.label(text = "Simple Skybox", icon ='WORLD_DATA')
            box.prop(rbx_prefs, 'rbx_sky_enum')
            split = box.split(factor = 0.5)
            col = split.column(align = True)
            col.label(text = "")
            split.operator("object.rbx_button_hdrifull", text = "Set Sky").rbx_hdri = 'sky'
            try:
                sky = bpy.data.objects['Sky Sphere']
            except:
                pass
            else:
                box.label(text='** Skybox Controls: **') 
                sky_0 = bpy.data.objects['Sky Sphere'].active_material.node_tree.nodes['Mapping'].inputs['Location']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Rotation:')
                split.prop(sky_0, 'default_value', text = "")
            box.label(text='*You may setup your own')
            box.label(text=' Skybox in Shading tab')                  


            ##### Animated Staging #####
            box = layout.box()
            box.operator('object.button_cmr', text = "Add Animated Staging", icon='IMPORT').cmr = 'staging'                        
            try:
                bpy.data.objects['Staging Camera']
            except:
                pass
            else:               
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Camera:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'staging-active'
            try:
                bkdrp = bpy.data.objects['Floor Plane']
            except:
                pass
            else:
                bkdrp_0 = bpy.data.objects['Floor Plane'].active_material.node_tree.nodes['Principled BSDF'].inputs['Base Color']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Backdrop:')
                split.prop(bkdrp_0, 'default_value', text = "")

            ##### Avatar Editor Room (New) #####
            box = layout.box()
            box.operator('object.button_cmr', text = "Add Avatar Editor Room", icon='IMPORT').cmr = 'edtr_append'                        
            try:
                bpy.data.objects['Avatar Editor Camera']
            except:
                pass
            else:               
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Camera:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'edtr-active'
                
                
            ##### Roblox Baseplate #####
            box = layout.box()
            box.operator('object.button_cmr', text = "Add Roblox Baseplate", icon='IMPORT').cmr = 'bsplt_append' 





        ######### Import from Roblox #########
        if rbx.is_logged_in:
            row = layout.row()
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_imp_beta else 'RIGHTARROW'
            row.prop(context.scene, 'subpanel_imp_beta', icon=icon, icon_only=True)
            row.label(text='Import from Roblox', icon='IMPORT')
            # some data on the subpanel
            if context.scene.subpanel_imp_beta:
                # Terms of Use gate: must accept before using Import from Roblox
                addon_prefs = context.preferences.addons[glob_vars.ADDON_ID].preferences
                if not addon_prefs.accepted_terms_of_use:
                    box = layout.box()
                    box.label(text="Please accept the Terms of Use", icon='INFO')
                    box.label(text="before using Import from Roblox.")
                    box.operator('object.rbx_terms_of_use', text="Terms of Use", icon='BOOKMARKS').action = "SHOW"
                else:
                    # ---- Import My Avatar (separate box above the ID/URL box) ----
                    ava_box = layout.box()
                    ava_box.enabled = not rbx_prefs.rbx_import_beta_active
                    ava_box.label(text='Import My Avatar', icon='USER')
                    try:
                        _cur_usr = glob_vars.get_login_info().get("user_name")
                    except Exception:
                        _cur_usr = None
                    _ava_btn_text = f"Import My Avatar ({_cur_usr})" if _cur_usr else "Import My Avatar"
                    ava_box.operator('object.rbx_import_user_avatar', text=_ava_btn_text, icon='TRACKING_REFINE_BACKWARDS')
                    ava_box.prop(rbx_prefs, 'rbx_avatar_separate_by_material', text='Separate by Material')

                    box = layout.box()

                    row_title = box.row()
                    row_title.label(text='Enter ID or URL')
                    row_title.operator('object.rbx_import_discovery_info_popup', text="", icon='INFO')
                    
                    row = box.row()
                    row.enabled = not rbx_prefs.rbx_import_beta_active
                    row.prop(rbx_prefs, 'rbx_item_field_entry', text ='')

                    row = box.row()
                    row.enabled = not rbx_prefs.rbx_import_beta_active
                    row.operator('object.rbx_import_discovery', text = "Asset Discovery")
                    
                    box_reset = box.box()
                    if rbx_prefs.rbx_import_beta_active:
                         box_reset.alert = True
                    box_reset.operator('object.rbx_import_reset', text = "Reset")
                    
                    if glob_vars.rbx_imp_error:
                        for idx, error_line in enumerate(glob_vars.rbx_imp_error.split('\n')):
                            if idx == 0:
                                box_reset.label(text=error_line, icon='ERROR')
                            else:
                                box_reset.label(text=error_line)

                    # Discovered Items UI
                    if hasattr(glob_vars, 'discovered_items_data') and glob_vars.discovered_items_data:
                            # Check if any category has items
                            has_items = any(glob_vars.discovered_items_data.values())
                            
                            if has_items:
                                box = layout.box()
                                box.label(text="Discovered Items:", icon='PREFERENCES')
                                
                                # Asset Details
                                if glob_vars.rbx_asset_name:
                                    box.label(text=f"Name: {glob_vars.rbx_asset_name}")
                                if getattr(glob_vars, 'rbx_asset_display_name', None):
                                    box.label(text=f"Display Name: {glob_vars.rbx_asset_display_name}")
                                if glob_vars.rbx_asset_type:
                                    box.label(text=f"Type: {glob_vars.rbx_asset_type}")
                                if glob_vars.rbx_asset_creator:
                                    box.label(text=f"Creator: {glob_vars.rbx_asset_creator}")

                                # Thumbnail Preview
                                try:
                                    if glob_vars.rbx_asset_name_clean:
                                        rbx_asset_img_prev = bpy.data.images.get(glob_vars.rbx_asset_name_clean + ".png")
                                        if rbx_asset_img_prev:
                                            rbx_asset_img_prev.preview_ensure()
                                            box.template_icon(rbx_asset_img_prev.preview.icon_id, scale=10.0)
                                except:
                                    pass
                                
                                # Import the configuration
                                from ..func_import_v2 import rbx_import_discovery as discovery_config

                                # Helper to draw a category box
                                def draw_discovery_category(layout, category_name, icon, enum_prop, download_operator_text):
                                    box = layout.box()
                                    
                                    # Header Row: Label + Options Button
                                    row_header = box.row()
                                    row_header.alert = True
                                    row_header.label(text=category_name, icon=icon)
                                    
                                    if category_name != "Classics":
                                        row_header.operator("object.rbx_import_discovery_options", text="", icon='PREFERENCES').category = category_name
                                    
                                    box.separator()

                                    if category_name in discovery_config.CHECKLIST_CATEGORIES:
                                        # Tick any subset; unticked items are skipped,
                                        # including by "Download Everything".
                                        discovery_config.draw_checklist_button(box, rbx_prefs, category_name)
                                    else:
                                        box.prop(rbx_prefs, enum_prop, text="")

                                    if category_name == "Dynamic Head" and getattr(glob_vars, 'rbx_default_head_used', False):
                                        # Manual text wrapping for info message
                                        col_info = box.column(align=True)
                                        col_info.label(text="Dynamic head not found in bundle,", icon='INFO')
                                        col_info.label(text="Default is used.")
                                    
                                    # Checkboxes and options are now handling in the pop-up operator
                                    
                                    box.separator()
                                    box.separator()
                                    box.operator('object.rbx_import_discovery_download', text=download_operator_text).category = category_name
                                    
                                    # User Request: Remove open folder button for Armature box
                                    if category_name not in ("Armature", "Models"):
                                        box.operator('object.rbx_import_discovery_open_folder', text="Open Folder").category = category_name
                                    else:
                                        if getattr(glob_vars, 'rbx_armature_warning_active', False):
                                            col_info = box.column(align=True)
                                            col_info.label(text="Armatures for older meshes", icon='ERROR')
                                            col_info.label(text="(below v4.00) are not supported.")

                                # Define categories to display
                                categories_to_draw = []
                                if glob_vars.discovered_items_data.get("Body Parts"):
                                    categories_to_draw.append(("Body Parts", 'OUTLINER_OB_ARMATURE', None, "Download Body Parts"))
                                if glob_vars.discovered_items_data.get("Accessory"):
                                    categories_to_draw.append(("Accessory", 'MOD_CLOTH', None, "Download Accessories"))
                                if glob_vars.discovered_items_data.get("Dynamic Head"):
                                    categories_to_draw.append(("Dynamic Head", 'MONKEY', None, "Download Dynamic Head"))
                                if glob_vars.discovered_items_data.get("Layered Cloth"):
                                    categories_to_draw.append(("Layered Cloth", 'MOD_CLOTH', None, "Download Layered Cloth"))
                                if glob_vars.discovered_items_data.get("Face Parts"):
                                    categories_to_draw.append(("Face Parts", 'FACESEL', None, "Download Face Parts"))
                                if glob_vars.discovered_items_data.get("Classics"):
                                    categories_to_draw.append(("Classics", 'MOD_CLOTH', None, "Download Classics"))
                                if glob_vars.discovered_items_data.get("Gear"):
                                    categories_to_draw.append(("Gear", 'MODIFIER', None, "Download Gear"))
                                
                                # Check if Armature category should be shown (if any mesh-containing category exists)
                                armature_relevant_cats = ["Body Parts", "Dynamic Head", "Layered Cloth", "Face Parts"]
                                if any(glob_vars.discovered_items_data.get(cat) for cat in armature_relevant_cats):
                                     categories_to_draw.append(("Armature", 'OUTLINER_OB_ARMATURE', None, "Download Armature"))

                                # Models category
                                if glob_vars.discovered_items_data.get("Models"):
                                    categories_to_draw.append(("Models", 'MESH_CUBE', None, "Download Model"))

                                # Places category
                                if glob_vars.discovered_items_data.get("Places"):
                                    categories_to_draw.append(("Places", 'WORLD', "rbx_enum_places", "Download Place"))

                                # Stack Layout (Vertical)
                                for cat_name, icon, enum, dl_text in categories_to_draw:
                                    draw_discovery_category(layout, cat_name, icon, enum, dl_text)
                                
                                # ── User Avatar Box (a pasted profile link; same import as Import My Avatar) ──
                                if glob_vars.discovered_items_data.get("User Avatar"):
                                    box = layout.box()
                                    row_header = box.row()
                                    row_header.alert = True
                                    row_header.label(text="User Avatar", icon='USER')
                                    box.separator()
                                    box.prop(rbx_prefs, 'rbx_avatar_separate_by_material', text='Separate by Material')
                                    box.separator()
                                    box.operator('object.rbx_import_discovery_download', text="Download Avatar",
                                                 icon='TRACKING_REFINE_BACKWARDS').category = "User Avatar"

                                # ── Animations Box (custom, separate from categories_to_draw) ──
                                if glob_vars.discovered_items_data.get("Animations"):
                                    box = layout.box()
                                    row_header = box.row()
                                    row_header.alert = True
                                    row_header.label(text="Animations", icon='ACTION')
                                    
                                    box.separator()
                                    
                                    # Armature selector (dropper)
                                    box.label(text="Target Armature:")
                                    box.prop(rbx_prefs, 'rbx_anim_armature_target', text="")
                                    
                                    box.separator()
                                    
                                    # Animation item selector
                                    box.prop(rbx_prefs, 'rbx_enum_animations', text="")
                                    
                                    # Check alt animations button (fetches + parses sub-animations)
                                    box.operator(
                                        'object.rbx_import_discovery_download',
                                        text="Check alt animations"
                                    ).category = "Animations"
                                    
                                    # Animation buttons (visible after download)
                                    anim_subs = getattr(glob_vars, 'rbx_anim_sub_items', [])
                                    if anim_subs:
                                        box.separator()
                                        box.label(text=f"Found {len(anim_subs)} animation(s):")
                                        for idx, sub in enumerate(anim_subs):
                                            box.operator(
                                                'object.rbx_import_discovery_download',
                                                text=sub.get('name', f"Animation {idx}"),
                                                icon='PLAY'
                                            ).category = f"Animations_Apply_{idx}"

                                # Download Everything Button - Only show if more than one category
                                # NOTE: Animations are excluded from Download Everything per user request
                                if len(categories_to_draw) > 1:
                                    box_dl_all = layout.box()
                                    box_dl_all.label(text="Process All:", icon='IMPORT')
                                    box_dl_all.label(text="Select checkboxes in above menus")
                                    box_dl_all.operator('object.rbx_import_discovery_download', text="Download Everything").category = "ALL_CATEGORIES"

                    box_tmp = layout.box()
                    box_tmp.operator('object.rbx_open_tmp_folder', text="Open Junk (tmp) Folder", icon='FILE_FOLDER')

        ######### Bounds #########
        #if rbx_assets_set == 1:
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_bounds else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_bounds', icon=icon, icon_only=True)
        row.label(text='Accessory Bounds', icon='CUBE')
        # some data on the subpanel
        if context.scene.subpanel_bounds:
            box = layout.box()
            box.prop(rbx_prefs, 'rbx_bnds_enum', text ='UGC')
            box.prop(rbx_prefs, 'rbx_bnds_hide')                
            split = box.split(factor = 0.5)
            col = split.column(align = True)            
            col.label(text = "")
            split.operator('object.button_bnds', text = "Spawn").bnds = "UGC"
            
            box = layout.box()
            box.prop(rbx_prefs, 'rbx_bnds_avatar_enum', text ='Avatars')             
            split = box.split(factor = 0.5)
            col = split.column(align = True)            
            col.label(text = "")
            split.operator('object.button_bnds', text = "Spawn").bnds = "AVA"
            
            box = layout.box()
            box.prop(rbx_prefs, 'rbx_bnds_lc_enum', text ='LC')              
            split = box.split(factor = 0.5)
            col = split.column(align = True)            
            col.label(text = "")
            split.operator('object.button_bnds', text = "Spawn").bnds = "LC"




        ######### Dummies #########
        row = layout.row()     
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_dummy else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_dummy', icon=icon, icon_only=True)
        row.label(text='Dummy', icon='OUTLINER_OB_ARMATURE')
        # some data on the subpanel
        if context.scene.subpanel_dummy:
            box = layout.box()
            box.label(text = 'Dummies')
            box.prop(rbx_prefs, 'rbx_dum_enum', text ='')
            split = box.split(factor = 0.5)
            col = split.column(align = True)
            col.label(text = "")
            split.operator('object.button_dmmy', text = "Spawn").dmy = 'Dummy'

            ######### Attach & Parent #########
            attach_parent.draw_attach_parent(layout, context)






        ######### Rigs #########
        row = layout.row()     
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_rigs else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_rigs', icon=icon, icon_only=True)
        row.label(text='Rigs', icon='OUTLINER_DATA_ARMATURE')
        # some data on the subpanel
        if context.scene.subpanel_rigs:
            box = layout.box()
            box.label(text = 'Roblox Rigged Models')
            box.operator('object.button_dmmy', text = "R15 Blocky Rig").dmy = 'R15 Blocky Rig'
            box.operator('object.button_dmmy', text = "R15 Woman Rig").dmy = 'R15 Woman Rig'
            box.operator('object.button_dmmy', text = "Plushie Template").dmy = 'Plushie Template'
            
            
            ######### iiXenix Rigs #########
            box = layout.box()
            box.label(text = 'iiXenix Rigs')
            box.operator('object.button_dmmy', text = "Multirig").dmy = 'Multirig'
            box.operator('object.button_dmmy', text = "Multirig Faceless").dmy = 'Multirig_faceless'



            ######### Paribes Rigs #########
            box = layout.box()
            box.label(text = 'Paribes Rig')

            # Check if folder exists
            #addon_path = os.path.dirname(os.path.abspath(__file__))
            #addon_path = os.path.dirname(os.path.realpath(__file__))
            aepbr_path = os.path.join(addon_path, glob_vars.rbx_aepbr_fldr)
            folder_exists = os.path.exists(aepbr_path)
            blend_files = glob.glob(os.path.join(aepbr_path, "*.blend"))
            if folder_exists and blend_files:
                #insert dummy operator
                box.operator('object.button_dmmy', text = "AEPBR").dmy = 'aepbr'
                ######## Update Notifier ########
                if glob_vars.aepbr_lts_ver is not None:
                    aepbr_cur_ver = get_aepbr_cur_ver()
                    if glob_vars.is_newer_version(glob_vars.aepbr_lts_ver, aepbr_cur_ver):
                        box.label(text = '')
                        box.label(text = '- - - - - - - ')
                        box.label(text = f"Update Available:  ({aepbr_cur_ver} -> {glob_vars.aepbr_lts_ver})")
                        box.label(text = glob_vars.aepbr_lts_title)
                        #box.operator('object.url_handler', text = "Release Notes " + glob_vars.lts_ver, icon='DOCUMENTS').rbx_link = "update"
                        if update_aepbr.aepbr_operator_state == "IDLE":
                            box.operator("wm.update_aepbr", text="Install Update", icon='IMPORT')
                            box.operator('object.url_handler', text = f"Release Notes v.{glob_vars.aepbr_lts_ver}", icon='DOCUMENTS').rbx_link = "aepbr notes"
                        elif update_aepbr.aepbr_operator_state == "DOWNLOADING":
                            # Display the progress bar
                            box.prop(update_aepbr.aepbr_current_operator, "progress", text="Downloading", slider=True)
                        elif update_aepbr.aepbr_operator_state == "INSTALLING":
                            box.label(text="Installing...")
                        elif update_aepbr.aepbr_operator_state == "ERROR":
                            box = layout.box()
                            box.alert = True  # 🔴 Makes the button red
                            box.label(text=f"Error: {update_aepbr.aepbr_error_message}", icon='ERROR')
            ### download rig if not installed
            else:
                if update_aepbr.aepbr_operator_state == "IDLE":
                    if glob_vars.aepbr_lts_ver is None:
                        box.enabled = False
                        box.operator("wm.update_aepbr", text=f"Dowload rig (v.{glob_vars.aepbr_lts_ver})", icon='IMPORT')
                        box.label(text="No inernet Connection", icon='ERROR')
                    else:
                        box.operator("wm.update_aepbr", text=f"Dowload rig (v.{glob_vars.aepbr_lts_ver})", icon='IMPORT')
                elif update_aepbr.aepbr_operator_state == "DOWNLOADING":
                    # Display the progress bar
                    box.prop(update_aepbr.aepbr_current_operator, "progress", text="Downloading", slider=True)
                elif update_aepbr.aepbr_operator_state == "INSTALLING":
                    box.label(text="Installing...")
                elif update_aepbr.aepbr_operator_state == "ERROR":
                    box = layout.box()
                    box.alert = True  # 🔴 Makes the button red
                    box.label(text=f"Error: {update_aepbr.aepbr_error_message}", icon='ERROR')

            box = layout.box()    
            box.operator('object.url_handler', text = "AEPBR Discord", icon='URL').rbx_link = "aepbr discord"
                






            ######### R6 Rig #########
            box = layout.box()
            box.label(text = 'R6 from Nuke (YT)')
            box.operator('object.button_dmmy', text = "Rigged R6").dmy = 'Rigged R6'
            ######### Wear Clothing #########
            box.label(text = '')
            box.label(text = 'Wear Character (Select Armature)')
            box.label(text = 'Currently Only R6 Rig is supported')
            if rbx.is_logged_in:
                box.operator('object.button_wear', text = "Modify Character").rbx_cloth = 'mod'
            else:
                row_mod = box.row()
                row_mod.enabled = False  # Greys out / disables the button
                row_mod.operator('object.button_wear', text = "Modify Character").rbx_cloth = 'mod'
                box.label(text = "Log in to Roblox (above) to use this", icon='INFO')
            
            cloth_panel = False
            try:
                rbx_object = bpy.context.selected_objects
                if len(rbx_object) == 1:
                    rbx_object = bpy.context.selected_objects[0]
                    if rbx_object.type == 'ARMATURE':
                        if 'cloth_mod' in rbx_object.name:
                            cloth_panel = True
                        else:
                            cloth_panel = False
                    else:
                        cloth_panel = False
                else:
                    cloth_panel = False
            except:
                pass 
            if cloth_panel == True:
                box = layout.box()
                box.label(text = '- - - - HEAD - - - -')
                #box.label(text = 'Head')
                rbx_cloth_head = bpy.data.materials[f"R6 Head_{rbx_object.name}"].node_tree.nodes['R6 Cloth']
                cloth_head = rbx_cloth_head.inputs['Skin Tone']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Skin Tone:')
                split.prop(cloth_head, "default_value", text = "")
                if glob_vars.rbx_face_filename == None:
                    box.label(text = 'Loaded Face: None')
                else:
                    box.label(text = f'Loaded Face: {glob_vars.rbx_face_name}')
                box.label(text = 'Enter Face ID or URL')
                box.prop(rbx_prefs, 'rbx_face', text ='')
                box.operator('object.button_wear', text = "Import").rbx_cloth = 'face'
                if glob_vars.rbx_face_netw_error != None:
                    box.label(text = glob_vars.rbx_face_netw_error, icon='ERROR') 
                #box.label(text = '')
                
                
                box = layout.box()
                box.label(text = '- - - - SHIRT - - - -')
                #box.label(text = 'Shirt')
                rbx_cloth_shirt = bpy.data.materials[f"R6 Shirt_{rbx_object.name}"].node_tree.nodes['R6 Cloth']
                cloth_shirt = rbx_cloth_shirt.inputs['Skin Tone']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Skin Tone:')
                split.prop(cloth_shirt, "default_value", text = "")
                if glob_vars.rbx_shirt_filename == None:
                    box.label(text = 'Loaded Shirt: None')
                else:
                    box.label(text = f'Loaded Shirt: {glob_vars.rbx_shirt_name}')
                box.label(text = 'Enter Shirt ID or URL')
                box.prop(rbx_prefs, 'rbx_shirt', text ='')
                box.operator('object.button_wear', text = "Import").rbx_cloth = 'shirt'
                if glob_vars.rbx_shirt_netw_error != None:
                    box.label(text = glob_vars.rbx_shirt_netw_error, icon='ERROR') 
                #box.label(text = '')
                
                
                box = layout.box()
                box.label(text = '- - - - TORSO - - - -')
                #box.label(text = 'Torso')
                rbx_cloth_torso = bpy.data.materials[f"R6 Torso_{rbx_object.name}"].node_tree.nodes['R6 Cloth']
                cloth_torso = rbx_cloth_torso.inputs['Skin Tone']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Skin Tone:')
                split.prop(cloth_torso, "default_value", text = "")
                if glob_vars.rbx_shirt_filename == None:
                    box.label(text = 'Loaded Shirt: None')
                else:
                    box.label(text = f'Loaded Shirt: {glob_vars.rbx_shirt_name}')
                if glob_vars.rbx_pants_filename == None:
                    box.label(text = 'Loaded Pants: None')
                else:
                    box.label(text = f'Loaded Pants: {glob_vars.rbx_pants_name}')
                #box.label(text = '')
                
                
                box = layout.box()
                box.label(text = '- - - - PANTS - - - -')
                #box.label(text = 'Pants')
                rbx_cloth_pants = bpy.data.materials[f"R6 Pants_{rbx_object.name}"].node_tree.nodes['R6 Cloth']
                cloth_pants = rbx_cloth_pants.inputs['Skin Tone']
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Skin Tone:')
                split.prop(cloth_pants, "default_value", text = "")
                if glob_vars.rbx_pants_filename == None:
                    box.label(text = 'Loaded Pants: None')
                else:
                    box.label(text = f'Loaded Pants: {glob_vars.rbx_pants_name}')
                box.label(text = 'Enter Pants ID or URL')
                box.prop(rbx_prefs, 'rbx_pants', text ='')
                box.operator('object.button_wear', text = "Import").rbx_cloth = 'pants'
                if glob_vars.rbx_pants_netw_error != None:
                    box.label(text = glob_vars.rbx_pants_netw_error, icon='ERROR') 
                
                box.label(text = '')
                box.operator('object.button_wear', text = "Textures Folder").rbx_cloth = "folder"
                




        ######### UGC Templates #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_ugc else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_ugc', icon=icon, icon_only=True)
        row.label(text='UGC templates', icon='ASSET_MANAGER')
        if context.scene.subpanel_ugc:

            ugc_box = layout.box()

            ######### Hairs #########
            row = ugc_box.row()     
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_hair else 'RIGHTARROW'
            row.prop(context.scene, 'subpanel_hair', icon=icon, icon_only=True)
            row.label(text='Hairs', icon='OUTLINER_OB_FORCE_FIELD')
            # some data on the subpanel
            if context.scene.subpanel_hair:
                box = ugc_box.box()
                box.label(text = 'Dummie Heads Only')
                box.prop(rbx_prefs, 'rbx_dum_hd_enum', text ='')
                split = box.split(factor = 0.5)
                col = split.column(align = True)            
                col.label(text = "")            
                split.operator('object.button_hair', text = "Spawn").rbx_hair = 'Dummy_head' 
            
                box.separator()
                split = box.split(factor = 0.7)
                col = split.column(align = True)
                col.label(text='Starter Hair Template:')
                split.operator('object.button_hair', text = "Add").rbx_hair = 'hair_template'
            
                box = ugc_box.box() 
                box.label(text = 'Bake Hair Texture')
                box.operator('object.button_hair', text = "Add Hair Shader").rbx_hair = 'hair_shader'


                try:
                    rbx_hair_color = bpy.data.objects['Hair Color']
                except:
                    pass
                else:
                    rbx_hair_cntrl = rbx_hair_color.active_material.node_tree.nodes['Hair shader v.2.0']
                    box.label(text='** Hair Color Controls: **')
                    hrs_0 = rbx_hair_cntrl.inputs['Hair Color']
                    hrs_1 = rbx_hair_cntrl.inputs['Hair Strands']
                    hrs_2 = rbx_hair_cntrl.inputs['Strands Color']
                    hrs_3 = rbx_hair_cntrl.inputs['Highlight Color']
                    hrs_4 = rbx_hair_cntrl.inputs['Highlight Scale']
                    hrs_5 = rbx_hair_cntrl.inputs['Top Position']
                    hrs_6 = rbx_hair_cntrl.inputs['Bottom Position']
                    hrs_7 = rbx_hair_cntrl.inputs['Bumps']
                
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Hair Color:')
                    split.prop(hrs_0, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Hair Strands:')
                    split.prop(hrs_1, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Strands Color:')
                    split.prop(hrs_2, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Highlight Color:')
                    split.prop(hrs_3, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Highlight Scale:')
                    split.prop(hrs_4, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Top Position:')
                    split.prop(hrs_5, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Bottom Position:')
                    split.prop(hrs_6, "default_value", text = "")
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Bumps:')
                    split.prop(hrs_7, "default_value", text = "")
            
                    box.separator()
                    split = box.split(factor = 0.3)
                    col = split.column(align = True)
                    col.label(text='')
                    split.operator('object.button_hair', text = "Bake Texture").rbx_hair = 'hair_bake'

                    box.operator('object.button_hair', text = "View Image").rbx_hair = 'hair_save'





            #### Chains ####
            row = ugc_box.row()
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_chain else 'RIGHTARROW'
            row.prop(context.scene, 'subpanel_chain', icon=icon, icon_only=True)
            row.label(text='Chains', icon='LINKED')
            if context.scene.subpanel_chain:
                box = ugc_box.box()
                box.operator('object.rbx_ugc_template', text="Spawn Chain 1", icon='ADD').action = 'chain_1'
                box.operator('object.rbx_ugc_template', text="Spawn Chain 2", icon='ADD').action = 'chain_2'
                box.separator()
                box.label(text="1. Adjust chain")
                box.label(text="2. Apply modifiers")
                box.label(text="3. Add texture")

            #### Fur ####
            row = ugc_box.row()
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_fur else 'RIGHTARROW'
            row.prop(context.scene, 'subpanel_fur', icon=icon, icon_only=True)
            row.label(text='Fur', icon='MOD_PARTICLES')
            if context.scene.subpanel_fur:
                box = ugc_box.box()
                _active = context.active_object
                _has_mesh = _active is not None and _active.type == 'MESH' and _active.select_get()
                apply_row = box.row()
                apply_row.enabled = _has_mesh
                apply_row.operator('object.rbx_ugc_template', text="Apply Fur to Mesh", icon='MOD_PARTICLES').action = 'apply_fur'

                _fur_ps = _active.particle_systems.get("RBX Fur") if _has_mesh else None
                if _fur_ps is not None and _fur_ps.settings is not None:
                    _s = _fur_ps.settings
                    box.separator()
                    split = box.split(factor=0.5)
                    split.column().label(text="Total Fur:")
                    split.prop(_s, "count", text="")
                    split = box.split(factor=0.5)
                    split.column().label(text="Fur/face:")
                    split.prop(_s, "userjit", text="")
                    split = box.split(factor=0.5)
                    split.column().label(text="Scale:")
                    split.prop(_s, "particle_size", text="")
                    split = box.split(factor=0.5)
                    split.column().label(text="Rotate:")
                    split.prop(_s, "phase_factor", text="")
                    _tmpl = _s.instance_object
                    if _tmpl is not None:
                        split = box.split(factor=0.5)
                        split.column().label(text="Rotate (fluff):")
                        split.prop(_tmpl, "rbx_fluff", text="")
                    box.separator()
                    box.operator('object.rbx_ugc_template', text="Convert Fur to meshes").action = 'convert_fur'
                    box.operator('object.rbx_ugc_template', text="Convert Fur to meshes (combined)").action = 'convert_fur_combined'

                box.separator()
                box.label(text="1. Apply fur to mesh")
                box.label(text="2. adjust values")
                box.label(text="3. Convert to mesh")
                box.separator()
                split = box.split(factor=0.5)
                split.operator('object.rbx_ugc_template', text="Fur Sample", icon='HIDE_OFF').action = 'fur_sample'


        ######### Layered Cloth Dummies #########
        row = layout.row()   
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_lc else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_lc', icon=icon, icon_only=True)
        row.label(text='Layered Cloth', icon='MATCLOTH')
        # some data on the subpanel
        if context.scene.subpanel_lc:
            box = layout.box()
            box.label(text = 'Cages')
            box.prop(rbx_prefs, 'rbx_lc_dum_enum', text ='')
            split = box.split(factor = 0.5)
            col = split.column(align = True) 
            col.operator('object.rbx_button_lc', text = "Cages").rbx_lc = "_Cage"           
            split.operator('object.rbx_button_lc', text = "Armature").rbx_lc = "_Arma"


            box = layout.box()
            try:
                if len(bpy.context.selected_objects) == 1: 
                    for i in bpy.context.selected_objects:
                        if i.type == 'ARMATURE':
                            box.prop(bpy.context.object, 'show_in_front', text ='Show Bones Infront')
                            box.prop(bpy.context.object.data, 'show_names', text ='Show Bone Names')
                else:
                    box.enabled=False
                    box.prop(rbx_prefs, 'rbx_bn_disabled', text ='Show Bones Infront')
                    box.prop(rbx_prefs, 'rbx_bn_disabled', text ='Show Bone Names')  
            except:
                box.enabled=False
                box.prop(rbx_prefs, 'rbx_bn_disabled', text ='Show Bones Infront')
                box.prop(rbx_prefs, 'rbx_bn_disabled', text ='Show Bone Names')   
                
            


            ###### LC ANIMATION TEST ######
            box = layout.box()
            row_title = box.row()
            row_title.label(text='LC Animation Test')
            row_title.operator('object.rbx_lc_anim_test_info_popup', text="", icon='INFO')
            box.label(text = '1. Select LC Armature')
            box.prop_search(scene, "rbx_lc_anim_armature", scene, "objects")
            box.label(text = '2. Select Rig to spawn')
            box.prop(rbx_prefs, 'rbx_lc_anim_v2_rig_enum', text = '')
            box.separator()
            box.operator('object.rbx_lc_anim_v2', text = "Spawn Rig", icon='ARMATURE_DATA')

            # Show animation controls only when rig is spawned
            from ..func_import_v2.func_lc_animations import _is_rig_spawned
            if _is_rig_spawned():
                box.separator()
                box.label(text = 'Animations:')
                # 2x2 grid: Idle Walk / Move Run
                row = box.row(align=True)
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Idle", icon='ARMATURE_DATA').anim_type = "IDLE"
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Walk", icon='ARMATURE_DATA').anim_type = "WALK"
                row = box.row(align=True)
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Move", icon='ARMATURE_DATA').anim_type = "MOVE"
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Run", icon='ARMATURE_DATA').anim_type = "RUN"
                row = box.row(align=True)
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Swim", icon='ARMATURE_DATA').anim_type = "SWIM"
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Climb", icon='ARMATURE_DATA').anim_type = "CLIMB"
                row = box.row(align=True)
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Jump", icon='ARMATURE_DATA').anim_type = "JUMP"
                row.operator('object.rbx_lc_anim_v2_add_anim', text="Fall", icon='ARMATURE_DATA').anim_type = "FALL"

                box.separator()
                # Play/Pause toggle + Delete Rig
                row = box.row()
                # Imported here (not at module level) to keep this lazy, as it was
                # when this used __import__.
                from ..func_import_v2 import func_lc_animations as _lc_anim_mod
                play_icon = 'PAUSE' if _is_rig_spawned() and _lc_anim_mod._LC_Anim_V2_Globals.animationIsPlaying else 'PLAY'
                row.operator('object.rbx_lc_anim_v2_play', text="Play / Pause", icon=play_icon)
                row.operator('object.rbx_lc_anim_v2_delete', text="Delete Rig", icon='TRASH')

                # Animation scrub slider (0-100% mapped to frame range)
                box.prop(scene, "rbx_lc_anim_scrub", text="Scrub", slider=True)

                # Speed control
                from ..func_import_v2.func_lc_animations import _LC_Anim_V2_Globals
                cur_speed = round(_LC_Anim_V2_Globals.currentSpeed, 2)
                box.label(text = 'Speed:')
                row = box.row(align=True)
                op = row.operator('object.rbx_lc_anim_v2_speed', text="0.1x", depress=(cur_speed == 0.10))
                op.speed = 0.1
                op = row.operator('object.rbx_lc_anim_v2_speed', text="0.25x", depress=(cur_speed == 0.25))
                op.speed = 0.25
                op = row.operator('object.rbx_lc_anim_v2_speed', text="0.5x", depress=(cur_speed == 0.50))
                op.speed = 0.5
                op = row.operator('object.rbx_lc_anim_v2_speed', text="1x", depress=(cur_speed == 1.00))
                op.speed = 1.0



        ######### Layered Cloth Samples #########
            box = layout.box()
            box.label(text = 'Roblox Samples from Github')
            box.prop(rbx_prefs, 'rbx_lc_spl_enum', text ='')
            split = box.split(factor = 0.5)
            col = split.column(align = True)            
            col.label(text = "")
            split.operator('object.rbx_button_lc', text = "Spawn").rbx_lc = "sample" 
            
            box = layout.box()
            box.operator('object.url_handler', text = "Roblox Github", icon='URL').rbx_link = "rbx github"  





        ######### Avatars #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_ava else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_ava', icon=icon, icon_only=True)
        row.label(text='Avatars', icon='COMMUNITY')
        # some data on the subpanel
        if context.scene.subpanel_ava:
            # Avatar templates:
            box = layout.box()
            box.label(text = 'Avatar Templates')
            box.prop(rbx_prefs, 'rbx_ava_enum', text ='')
            split = box.split(factor = 0.5)
            col = split.column(align = True)            
            col.label(text = "")            
            split.operator('object.rbx_button_ava', text = "Spawn").rbx_ava = 'avatar'
                
            # Clean props:
            box = layout.box()                  
            box.label(text = "Mesh Custom Properties")
            box.operator('object.rbx_button_ava', text="Clean Up All").rbx_ava = "clear" 
            row_facs = box.row()
            row_facs.enabled = (len(bpy.context.selected_objects) == 1)
            row_facs.operator('object.rbx_button_ava', text="Add FACS Properties (Head Only)").rbx_ava = "add_facs" 
            row_facs2 = box.row()
            is_arma_selected = (len(bpy.context.selected_objects) == 1 and bpy.context.selected_objects[0].type == 'ARMATURE')
            row_facs2.enabled = is_arma_selected
            row_facs2.operator('object.rbx_button_ava', text="Add FACS Animation (Arma)").rbx_ava = "add_facs_anim" 
            
            if not is_arma_selected:
                glob_vars.rbx_facs_anim_error = None
            
            if getattr(glob_vars, 'rbx_facs_anim_error', None):
                import textwrap
                err_text = glob_vars.rbx_facs_anim_error
                wrapped = textwrap.wrap(err_text, width=40)
                for i, line in enumerate(wrapped):
                    box.label(text=line, icon='ERROR' if i == 0 else 'NONE')
            
            # Renamer:
            box = layout.box()
            box.label(text = "Select Objects to remove .000")
            box.label(text = "ps: not always works")
            box.operator('object.rbx_button_ava', text="Rename All").rbx_ava = "rename" 

            # Hide Att:
            box = layout.box()
            box.label(text = "Hide all Att in selected:")
            box.operator('object.rbx_button_ava', text="Hide All").rbx_ava = "hide" 
            box.operator('object.rbx_button_ava', text="UnHide Them").rbx_ava = "unhide" 
            box.label(text = "(only the ones you hide before)")





        ######### Cameras #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_cams else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_cams', icon=icon, icon_only=True)
        row.label(text='Cameras and Lights', icon='CAMERA_DATA')
        # some data on the subpanel
        if context.scene.subpanel_cams: 
            box = layout.box()                  
            box.operator('object.button_cmr', text = "Add 4 Cameras Setup", icon='IMPORT').cmr = 'append' 
            try:
                bpy.data.objects['Camera_F']
            except:
                pass
            else:               
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Camera Front:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'Camera_F_active'
                
            try:
                bpy.data.objects['Camera_B']
            except:
                pass
            else:                       
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Camera Back:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'Camera_B_active'
            try:
                bpy.data.objects['Camera_L']
            except:
                pass
            else:                           
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='  Camera Left:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'Camera_L_active'
            try:
                bpy.data.objects['Camera_R']
            except:
                pass
            else:                           
                #box = layout.box()
                split = box.split(factor = 0.5)
                col = split.column(align = True)
                col.label(text='Camera Right:')
                split.operator('object.button_cmr', text = "Set Active").cmr = 'Camera_R_active' 
            try:
                bpy.context.active_object.name
            except:
                pass
            else:
                for i in range(len(glob_vars.cams)):
                    if bpy.context.active_object.name == glob_vars.cams[i]:                            
                        #row = layout.row()
                        split = box.split(factor = 0.4)
                        col = split.column(align = True)
                        col.label(text='')
                        split.operator('object.button_cmr', text = "Preview", icon='HIDE_OFF').cmr = 'preview'
            try:
                 bpy.context.active_object.name
            except:
                pass
            else:
                for i in range(len(glob_vars.cams)):
                    if bpy.context.active_object.name == glob_vars.cams[i]:                                
                        #row = layout.row()
                        box.prop(bpy.context.scene.render, "film_transparent", text = "Transparent background")                        
                        split = box.split(factor = 0.4)
                        col = split.column(align = True)
                        col.label(text='')
                        split.operator('render.render', text = "Render", icon='RENDER_STILL')



        ######### AI Texture Fill #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_aifill else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_aifill', icon=icon, icon_only=True)
        row.label(text='AI Texture Fill', icon='TPAINT_HLT')
        if context.scene.subpanel_aifill:
            try:
                from .ai_texture_fill import ui as aifill_ui
                aifill_ui.draw_section(layout, context)
            except Exception as e:
                layout.label(text=f"AI Texture Fill error: {e}", icon='ERROR')



        ######### Armature #########
        #row = layout.row()
        bn_icon = 'HANDLETYPE_AUTO_CLAMP_VEC'
        #icon = 'DOWNARROW_HLT' if context.scene.subpanel_bn else 'RIGHTARROW'
        #row.prop(context.scene, 'subpanel_bn', icon=icon, icon_only=True)
        #row.label(text='Animation (Advanced)', icon='OUTLINER_DATA_ARMATURE')
        # some data on the subpanel
        if False: #context.scene.subpanel_bn:
            box = layout.box()
            box.operator('object.url_handler', text = "How to Use", icon='HELP').rbx_link = "Guide_Armature"
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_bn_st1 else 'RIGHTARROW'
            box.prop(context.scene, 'subpanel_bn_st1', icon=icon, icon_only=False, text='Step-1 (Add Armature)')
            # some data on the subpanel
            if context.scene.subpanel_bn_st1:               
                ##### STEP-1 #####  
                bn_exist = 0 
                try:
                    for i in bpy.context.selected_objects:
                        if i.type == 'ARMATURE':
                            bn_exist = 1
                            break
                except:
                    pass

                box.prop(rbx_prefs, 'rbx_arma_enum', text ='')
                split = box.split(factor = 0.5)
                col = split.column(align = True)            
                col.label(text = "")            
                split.operator('object.button_bn', text = "Add Armature").bn = 'arma'

                if bn_exist == 1:             
                    #box = layout.box()
                    split = box.split(factor = 0.5)
                    col = split.column(align = True)
                    col.label(text='Show Bones:')
                    split.prop(context.object,'show_in_front')
                box.label(text='          -------------------------------------  ')
                box.label(text='You may try from Step-4')
                box.label(text='If no work - back to Step-2')
            
            ##### STEP-2 #####    
            box = layout.box()
            box.label(text='Step-2 (Prepare Mesh):', icon=bn_icon)
            box.operator('object.button_bn', text = "Recalculate Normals", icon='NORMALS_FACE').bn = 'normal'
            if glob_vars.msh_selection:
                box.label(text=glob_vars.msh_selection, icon='ERROR')
            if glob_vars.msh_error == 'done_nml':
                box.label(text='Recalucalting Done!', icon='CHECKMARK')             
            
            ##### STEP-3 #####
            #CALCULATE DOUBLES
            box = layout.box()
            box.label(text='Step-3 (Double Vertices):', icon=bn_icon)            
            msh_exist = 0 
            dbls_msg = None
            try:
                if len(bpy.context.selected_objects) != 1:
                    dbls_msg = 'Select 1 Object'
                else:
                    if bpy.context.selected_objects[0].type != 'MESH':
                        dbls_msg = 'Object Must be a Mesh'
                    else:
                        msh_exist = 1
                        dbls_msg = None
            except:
                pass    
            if msh_exist == 1:
                try:
                    # Get the active mesh
                    me = bpy.context.object.data
                except:
                    pass #dbls_msg = 'No Mesh Selected'
                else:
                    dbls_msg = None
                    distance = 0.0001 # remove doubles tolerance
                    # Get a BMesh representation
                    bm = bmesh.new()   # create an empty BMesh
                    bm.from_mesh(me)   # fill it in from a Mesh
                    len_bef = len(bm.verts)
                    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist = distance)
                    len_af = len(bm.verts)
                    doubles = len_bef - len_af
                    bm.clear()
                    bm.free()  # free and prevent further access
                    box.label(text='Doubles Found: ' + str(doubles), icon='INFO')
            if dbls_msg:
                box.label(text=dbls_msg, icon='ERROR')
                box.label(text='Doubles Found: ERROR!', icon='INFO')                     
                 
            box.operator('object.button_bn', text = "Remove Double Vertices", icon='VERTEXSEL').bn = 'doubles'
            if glob_vars.msh_selection:
                box.label(text=glob_vars.msh_selection, icon='ERROR')
            if glob_vars.msh_error == 'done_vts':  
                box.label(text='Remove Doubles Done!', icon='CHECKMARK')
            # MESH SMOOTHING #
            msh_exist = 0 
            try:
                for i in bpy.context.selected_objects:
                    if i.type == 'MESH':
                        msh_exist = 1
                        break
            except:
                pass                     
            if msh_exist == 1:
                box.label(text='(Optional, Might help look better):')             
                split = box.split(factor = 0.6)
                col = split.column(align = True)
                col.label(text='Mesh Smoothing:')
                try:
                    if float(glob_vars.bldr_fdr) < 4.1:
                        split.prop(context.object.data,'use_auto_smooth', text='Auto')
                    else:
                        split.operator('object.shade_auto_smooth', text='Auto Smooth')
                except:
                    pass               
            
            ##### STEP-4 #####       
            box = layout.box() 
            box.label(text='Step-4:', icon=bn_icon)            
            box.label(text="Adjust Bones in 'Edit Mode'")
            box.label(text="If needed")
            
            ##### STEP-5 #####
            box = layout.box()
            box.label(text='Step-5:', icon=bn_icon)
            box.label(text='Select Mesh + Bones, then Parent')
            box.operator('object.button_bn', text = "Parent Bones and Mesh", icon='BONE_DATA').bn = 'parent'

            if glob_vars.bn_selection:
                box.label(text=glob_vars.bn_selection, icon='ERROR')
            if glob_vars.bn_error:
                if glob_vars.bn_error == 1:
                    box.label(text='Error, need rectify Mesh', icon='ERROR')
                    glob_vars.bn_error == None
                if glob_vars.bn_error == 2:
                    glob_vars.bn_error == None
                    box.label(text='Parenting Done!', icon='CHECKMARK')
                    box.label(text='Step-6 (Optional):', icon=bn_icon)
                    box.label(text='You can also now export this')
                    box.label(text='Model as .fbx to Mixamo for')
                    box.label(text='animation. (No need redo bones)')
                    box.operator('object.url_handler', text = "Go to Mixamo", icon='URL').rbx_link = "mixamo"
        
        #### Other Functions ####
        row = layout.row()
        row = layout.row()
        row = layout.row()





        ######## Upload to Roblox ########
        if rbx.is_logged_in:
            row = layout.row()
            icon = 'DOWNARROW_HLT' if context.scene.subpanel_upload else 'RIGHTARROW'
            row.prop(context.scene, 'subpanel_upload', icon=icon, icon_only=True)
            row.label(text='Upload to Roblox', icon='COLLAPSEMENU')
            if context.scene.subpanel_upload:
                from ..oauth.lib.upload_operator import RBX_OT_upload  # Local import
                from ..oauth.lib.upload_animation_operator import RBX_OT_upload_animation  # Local import
                from ..oauth.lib import status_indicators  # Local import
                from .. import glob_vars as _gv

                upload_section_box = layout.box()
                upload_section_box.prop(rbx, "creator")
                upload_section_box.prop(rbx_prefs, "rbx_upload_mode", text="")
                upload_section_box.separator()

                if rbx.is_processing_login_or_logout:
                    upload_section_box.label(text="Refreshing Login. Please wait", icon='ERROR')

                elif rbx_prefs.rbx_upload_mode == 'MESH':
                    upload_section_box.prop(rbx_prefs, "rbx_upload_as_new")
                    upload_section_box.row().operator(RBX_OT_upload.bl_idname)

                    from ..oauth.lib.get_selected_objects import get_selected_objects  # Local import
                    selected_text = ", ".join(obj.name for obj in get_selected_objects(context))
                    if selected_text:
                        upload_section_box.row().label(text="Selected Objects:", icon="RESTRICT_SELECT_OFF")
                        upload_section_box.box().label(text=selected_text)

                    status_indicators.draw_statuses(context.window_manager, upload_section_box)

                    if _gv.rbx_last_mesh_upload_url:
                        upload_section_box.separator()
                        link_op = upload_section_box.operator("wm.url_open", text="View on Roblox", icon='URL')
                        link_op.url = _gv.rbx_last_mesh_upload_url
                        copy_op = upload_section_box.operator("rbx.copy_to_clipboard", text="Copy ID to Clipboard", icon='COPYDOWN')
                        copy_op.text = _gv.rbx_last_mesh_upload_id or ""

                else:  # ANIMATION
                    selected = context.selected_objects
                    is_armature_selected = len(selected) == 1 and selected[0].type == "ARMATURE"

                    upload_section_box.prop(rbx_prefs, "rbx_upload_anim_as_new")
                    upload_section_box.prop(rbx_prefs, "rbx_upload_anim_name", text="Name")
                    if not rbx_prefs.rbx_upload_anim_name and is_armature_selected:
                        arm = selected[0]
                        if arm.animation_data and arm.animation_data.action:
                            upload_section_box.label(text=f"Will use: {arm.animation_data.action.name}", icon='ACTION')
                    upload_section_box.prop(rbx_prefs, "rbx_upload_anim_desc", text="Description (optional)")


                    safe_zone_row = upload_section_box.row()
                    safe_zone_row.enabled = is_armature_selected
                    safe_zone_row.prop(scene, "rbx_show_safe_zone", text="Show Safe Zone")

                    
                    check_row = upload_section_box.row()
                    has_action = is_armature_selected and bool(
                        selected[0].animation_data and selected[0].animation_data.action
                    )
                    check_row.enabled = has_action
                    check_row.operator("rbx.check_animation_emote", icon='DRIVER_DISTANCE')

                
                    anim_row = upload_section_box.row()
                    anim_row.enabled = is_armature_selected and rbx.num_objects_uploading == 0
                    anim_row.operator(RBX_OT_upload_animation.bl_idname)

                    if not is_armature_selected:
                        upload_section_box.label(text="Select an armature to upload animation", icon='INFO')

                    ### Advanced Upload (KeyframeSequence pasted into Studio) ###
                    from ..func_import_v2 import rbx_build_keyframesequence as _adv  # Local import

                    upload_section_box.separator(type='LINE')

                    adv_row = upload_section_box.row(align=True)
                    adv_row.prop(rbx_prefs, "rbx_adv_upload")
                    adv_row.operator('object.rbx_adv_upload_info_popup', text="", icon='INFO', emboss=False)

                    if rbx_prefs.rbx_adv_upload:
                        adv_box = upload_section_box.box()
                        adv_box.prop(rbx_prefs, "rbx_adv_anim_name", text="Name")

                        gen_row = adv_box.row()
                        gen_row.enabled = is_armature_selected
                        if _adv.copied_recently():
                            gen_row.operator("rbx.generate_keyframes",
                                             text="Copied to Clipboard", icon='CHECKMARK')
                        else:
                            gen_row.operator("rbx.generate_keyframes", icon='COPYDOWN')

                    status_indicators.draw_statuses(context.window_manager, upload_section_box)

                    if _gv.rbx_last_anim_upload_url:
                        upload_section_box.separator()
                        link_op = upload_section_box.operator("wm.url_open", text="View on Roblox", icon='URL')
                        link_op.url = _gv.rbx_last_anim_upload_url
                        copy_op = upload_section_box.operator("rbx.copy_to_clipboard", text="Copy ID to Clipboard", icon='COPYDOWN')
                        copy_op.text = _gv.rbx_last_anim_upload_id or ""

                        



        ######### Other Functions #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_other else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_other', icon=icon, icon_only=True)
        row.label(text='Quick Functions:', icon='COLLAPSEMENU')
        # some data on the subpanel
        if context.scene.subpanel_other:

            box = layout.box()
            objs = None
            mat = None
            try:
                objs = bpy.context.selected_objects
                try:
                    mat = bpy.context.object.active_material
                except:
                    pass
            except:
                pass

            if objs:
                if len(objs) == 1: 
                    if mat:
                        box.label(text='Culling Option', icon='HIDE_ON') 
                        box.label(text='(Hide flipped faces, like in Roblox)') 
                        box.prop(bpy.context.object.active_material, 'use_backface_culling', text='Backface Culling', icon='FACESEL')
                    else:
                        box.enabled=False
                        box.label(text='Culling Option (Add Material)', icon='HIDE_ON')
                        box.label(text='(Hide flipped faces, like in Roblox)') 
                        box.operator("object.rbx_button_of", text = "Backface Culling",  icon='FACESEL') #Fake button 
                else:
                    box.enabled=False
                    box.label(text='Culling Option (Select 1 Object)', icon='HIDE_ON')
                    box.label(text='(Hide flipped faces, like in Roblox)') 
                    box.operator("object.rbx_button_of", text = "Backface Culling",  icon='FACESEL') #Fake button
            else:
                box.enabled=False
                box.label(text='Culling Option (Select Object)', icon='HIDE_ON')
                box.label(text='(Hide flipped faces, like in Roblox)') 
                box.operator("object.rbx_button_of", text = "Backface Culling",  icon='FACESEL') #Fake button    
            

            box = layout.box()
            box.label(text='Normals', icon='ORIENTATION_NORMAL')
            box.prop(bpy.context.space_data.overlay, 'show_face_orientation', text='Show Face Orientation', icon='NORMALS_FACE')  
            box.prop(rbx_prefs, 'rbx_face_enum')
            split = box.split(factor = 0.5)
            col = split.column(align = True)
            col.operator("object.rbx_button_of", text = "Recalc Outside").rbx_of = 'outside'
            split.operator("object.rbx_button_of", text = "Recalc Inside").rbx_of = 'inside' 
            box.operator("object.rbx_button_of", text = "Flip Normals").rbx_of = 'flip' 
            
            box = layout.box()
            try:
                if len(bpy.context.selected_objects) == 1: 
                    box.label(text='Glowing UGC', icon='SHADING_SOLID')
                    box.operator("object.rbx_button_of", text = "Make Item Glow").rbx_of = 'glow'
                    box.operator("object.rbx_button_of", text = "Remove Glowing").rbx_of = 'unglow'            
                else:
                    box.enabled=False
                    box.label(text='Glowing UGC (Select Object)', icon='SHADING_SOLID')
                    box.operator("object.rbx_button_of", text = "Make Item Glow").rbx_of = 'glow'
                    box.operator("object.rbx_button_of", text = "Remove Glowing").rbx_of = 'unglow'
            except:
                pass


            #### Make Outline ####
            box = layout.box()
            if objs:
                if len(objs) == 1: 
                    if mat:
                        box.label(text='UGC Outline ', icon='HIDE_ON') 
                        box.operator("object.rbx_button_of", text = "Make Outline").rbx_of = 'make_outline'
                        
                        if 'RBX_Outline_mat' in objs[0].material_slots and 'RBX_Outline' in objs[0].modifiers:
                            mat = bpy.data.materials.get("RBX_Outline_mat")
                            color = mat.node_tree.nodes['RGB']
                            box.label(text='** Outline Controls: **')
                            col_0 = color.outputs[0]
                            
                            split = box.split(factor = 0.5)
                            col = split.column(align = True)
                            col.label(text='Preview Color:')
                            split.prop(col_0, "default_value", text = "")
                            
                            box.prop(bpy.context.object.modifiers["RBX_Outline"], 'thickness', text='Outline Thickness:')
                            
                            box.label(text='')
                            box.label(text='** Add Outline to UGC: **')
                            box.operator("object.rbx_button_of", text = "Apply Outline").rbx_of = 'apply_outline'
                            box.label(text='*Outline faces will be added to your')
                            box.label(text='object and UV moved outside.')
                            box.label(text='Just move that UV to the color')
                            box.label(text='that you need or re-unwrap it')
                    else:
                        box.enabled=False
                        box.label(text='UGC Outline (Add Material)', icon='HIDE_ON')
                        box.operator("object.rbx_button_of", text = "Make Outline").rbx_of = 'make_outline'
                else:
                    box.enabled=False
                    box.label(text='UGC Outline (Select 1 Object)', icon='HIDE_ON')
                    box.operator("object.rbx_button_of", text = "Make Outline").rbx_of = 'make_outline'
            else:
                box.enabled=False
                box.label(text='UGC Outline (Select Object)', icon='HIDE_ON')
                box.operator("object.rbx_button_of", text = "Make Outline").rbx_of = 'make_outline' 





        ######### Export Functions #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_export else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_export', icon=icon, icon_only=True)
        row.label(text='File Export:', icon='COLLAPSEMENU')
        # some data on the subpanel
        if context.scene.subpanel_export:
                        
            #### Export FBX UGC ####
            row = layout.row()
            row = layout.row()
            box = layout.box()
            box.label(text='UGC Item Export:')
            
            is_valid_ugc = False
            if len(context.selected_objects) == 1:
                obj = context.selected_objects[0]
                if obj.type == 'MESH':
                    is_valid_ugc = True
                    
            try:
                if is_valid_ugc: 
                    box.prop(rbx_prefs, 'rbx_of_orig', text = "Set Origin to Geometry") 
                    box.prop(rbx_prefs, 'rbx_of_trsf', text = "Apply All Transforms")  
                    box.operator('object.rbx_operators', text = "Export FBX", icon='EXPORT').rbx_operator = 'exp_fbx'
                else:
                    box.label(text='Select 1 Mesh for FBX Export', icon='ERROR')
            except:
                box.label(text='Select 1 Mesh for FBX Export', icon='ERROR')                                          


            #### Export FBX LC ####
            row = layout.row()
            box = layout.box()
            box.label(text='Layered Cloth Export:')
            box.label(text='Make sure you select these:')
            box.label(text='1. Armature')
            box.label(text='2. YourItem in Armature')
            box.label(text='3. ItemName_OuterCage')
            box.label(text='4. ItemName_InnerCage')
            try:
                if len(bpy.context.selected_objects) >= 4:  
                    box.operator('object.rbx_operators', text = "Export FBX", icon='EXPORT').rbx_operator = 'exp_fbx_lc'
                else:
                    box.label(text='Some items not selected', icon='ERROR')
            except:
                box.label(text='Some items not selected', icon='ERROR')  
            
            
            #### Export Animation ####
            row = layout.row()
            box = layout.box()
            box.label(text='Animation Export:')
            
            is_valid_anim_rig = False
            active_obj = context.active_object
            if active_obj and active_obj.type == 'ARMATURE':
                if active_obj.animation_data and active_obj.animation_data.action:
                    is_valid_anim_rig = True
            
            row_op = box.row()
            row_op.enabled = is_valid_anim_rig
            row_op.operator('object.rbx_operators', text="Export Animation", icon='ACTION').rbx_operator = 'exp_fbx_anim'
            
            if not is_valid_anim_rig:
                box.label(text='Select Armature with animation', icon='INFO')
            
            
            #### Export Avatar ####
            row = layout.row()
            box = layout.box()
            box.label(text='Avatar Export:')
            box.label(text='Select all parts 1st')
            box.operator('object.rbx_button_ava', text="Export Avatar").rbx_ava = 'export'

        
                

        ######### Pie Menu #########
        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_pie else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_pie', icon=icon, icon_only=True)
        row.label(text='Pie Menu:', icon='COLLAPSEMENU')
        # some data on the subpanel
        if context.scene.subpanel_pie:
                        
            #### Export FBX UGC ####
            box = layout.box()
            box.operator_context = "INVOKE_DEFAULT" if True else "EXEC_DEFAULT"
            
            split = box.split(factor = 0.5)
            col = split.column(align = True)
            col.label(text='Shortcut:')
            try:
                split.prop(menu_pie.find_user_keyconfig('F85A6'), 'type', text='', full_event=True)
                menu_pie.sync_pie_shortcuts()
            except Exception:
                split.label(text='Shortcut not found')
            box.label(text='In Edit Mode it replaces Y (Split):', icon='INFO')
            box.label(text='pick another key here if you use Split.', icon='BLANK1')





        #### Discord Support Server ####                
        row = layout.row()
        row.label(text='          -------------------------------------  ') 
        row = layout.row() 
        row.operator("object.rbx_button_of", text = "Install Cool Theme", icon='BRUSHES_ALL').rbx_of = 'theme_install'
        row = layout.row()  
        row.operator('object.url_handler', text = "Discord Support Server", icon='URL').rbx_link = "discord"
        row = layout.row() 
        row.operator('object.url_handler', text = "Keep RBX Toolbox free \U0001F49B", icon='URL').rbx_link = "buy coffee"

        row = layout.row()
        icon = 'DOWNARROW_HLT' if context.scene.subpanel_support else 'RIGHTARROW'
        row.prop(context.scene, 'subpanel_support', icon=icon, icon_only=True)
        row.label(text='Support with Robux', icon='FUND')
        # some data on the subpanel
        if context.scene.subpanel_support:
            box = layout.box()
            split_sup = box.split(factor = 0.2)
            col_sup = split_sup.column(align = True)       
            col_sup.label(text="", icon="LAYERGROUP_COLOR_04")
            split_sup.operator("object.url_handler", text = "Supporter (10 Bobuc)").rbx_link = 'tips 10'
            split_sup = box.split(factor = 0.2)
            col_sup = split_sup.column(align = True)       
            col_sup.label(text="", icon="LAYERGROUP_COLOR_03")
            split_sup.operator("object.url_handler", text = "Hero (50 Bobuc)").rbx_link = 'tips 50'
            split_sup = box.split(factor = 0.2)
            col_sup = split_sup.column(align = True)       
            col_sup.label(text="", icon="LAYERGROUP_COLOR_06")
            split_sup.operator("object.url_handler", text = "Legend (500 Bobuc)").rbx_link = 'tips 500'
            split_sup = box.split(factor = 0.2)
            col_sup = split_sup.column(align = True)       
            col_sup.label(text="", icon="LAYERGROUP_COLOR_07")
            split_sup.operator("object.url_handler", text = "Epic (1000 Bobuc)").rbx_link = 'tips 1000'
            split_sup = box.split(factor = 0.2)
            col_sup = split_sup.column(align = True)
            col_sup.label(text="", icon="LAYERGROUP_COLOR_08")
            split_sup.operator("object.url_handler", text = "Mythic (10000 Bobuc)").rbx_link = 'tips 10000'

    