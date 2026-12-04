import bpy
import requests
from . import glob_vars
import xml.etree.ElementTree as ET


def has_internet_connection(test_url="https://github.com", timeout=5):
    try:
        requests.get(test_url, timeout=timeout)
        return True
    except (requests.ConnectionError, requests.Timeout):
        return False
    

def get_name_and_ver(url): 
    try:
        full_xml = requests.get(url, allow_redirects=True).text
    except:
        print(f"ERROR getting info from: {url}")
        return None
    else:
        # Parse the XML data
        namespace = {"atom": "http://www.w3.org/2005/Atom"}  # Namespace mapping
        root = ET.fromstring(full_xml)
        # Get the latest entry (first one)
        latest_entry = root.find("atom:entry", namespace)
        # Extract title
        latest_title = latest_entry.find("atom:title", namespace).text
        # Extract tag from the link URL
        link = latest_entry.find("atom:link", namespace).attrib["href"]
        latest_tag = link.split("/")[-1]  # Extract last part of URL
    return latest_title, latest_tag


def _pick_zip(names, prefer=None):
    """Best .zip among release file names: one containing `prefer`, else the first."""
    zips = [n for n in names if n.lower().endswith(".zip")]
    if prefer:
        for n in zips:
            if prefer.lower() in n.lower():
                return n
    return zips[0] if zips else None


def get_latest_release(repo, prefer=None, timeout=10):
    """Latest published release of a GitHub repo: (title, tag, zip_url) or None.

    The zip URL is read from the files actually attached to the release, so the
    update works whatever the zip, release title or tag is called.
      1. GitHub API /releases/latest (skips drafts and pre-releases).
      2. If the API is unavailable (e.g. its 60 requests/hour limit per IP): the
         public releases feed for title + tag, and the release's file list page
         for the zip.
    zip_url is None if no attached .zip could be found.
    """
    import re
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}/releases/latest",
                         headers={"Accept": "application/vnd.github+json"}, timeout=timeout)
        if r.status_code == 200:
            d = r.json()
            assets = {a["name"]: a["browser_download_url"] for a in d.get("assets", [])}
            name = _pick_zip(list(assets), prefer)
            return d.get("name") or d.get("tag_name"), d.get("tag_name"), assets.get(name)
        print(f"GitHub API {r.status_code} for {repo}, using the releases feed instead.")
    except Exception as e:
        print(f"GitHub API error for {repo}: {e}")

    result = get_name_and_ver(f"https://github.com/{repo}/releases.atom")
    if result is None:
        return None
    title, tag = result
    zip_url = None
    try:
        html = requests.get(f"https://github.com/{repo}/releases/expanded_assets/{tag}", timeout=timeout).text
        links = re.findall(r'href="(/[^"]+/releases/download/[^"]+)"', html)
        by_name = {l.rsplit("/", 1)[-1]: "https://github.com" + l for l in links}
        name = _pick_zip(list(by_name), prefer)
        zip_url = by_name.get(name)
    except Exception as e:
        print(f"Could not list release files for {repo} {tag}: {e}")
    return title, tag, zip_url



class RBX_PG_discovery_item(bpy.types.PropertyGroup):
    """One tickable row in an Import from Roblox checklist (Accessory, Armature).

    The built-in `name` holds the label shown next to the checkbox.
    Must be registered before PROPERTIES_RBX, which holds a collection of these.
    """
    item_id : bpy.props.StringProperty() # type: ignore
    category : bpy.props.StringProperty() # type: ignore
    enabled : bpy.props.BoolProperty(name="Include", default=True) # type: ignore


class PROPERTIES_RBX(bpy.types.PropertyGroup):

    name : bpy.props.StringProperty(name= "ver", default="", maxlen=40) #Not in use, key in data      # type: ignore

    # Tick lists for Import from Roblox categories where the user picks any
    # subset of items (filled by Asset Discovery, see rbx_import_discovery.py).
    rbx_discovery_items : bpy.props.CollectionProperty(type=RBX_PG_discovery_item) # type: ignore



    ##### HDRI & SKY #####
    rbx_hdri_enum : bpy.props.EnumProperty(
        name = "HDRI",
        description = "Set HDRI",
        default='OP1',
        items = [('OP1', "Blender Default", ""),
                 ('OP2', "City", ""),
                 ('OP3', "Courtyard", ""),
                 ('OP4', "Forest", ""),
                 ('OP5', "Interior", ""),
                 ('OP6', "Night", ""),
                 ('OP7', "Studio", ""),
                 ('OP8', "Sunrise", ""),
                 ('OP9', "Sunset", "")   
                ]
        )  # type: ignore
        
    rbx_sky_enum : bpy.props.EnumProperty(
        name = "Sky",
        description = "Set Sky",
        default='OP1',
        items = [('OP1', "Sky 1", ""),
                 ('OP2', "Sky 2", ""),
                 ('OP3', "Sky 3", "") 
                ]
        )  # type: ignore





    #######################
    #### RBX IMPORT V2 ####
    #######################

    ### Item Type Selector (import) ###    
    rbx_item_field_type_selector : bpy.props.EnumProperty(
        name = "Item Type",
        description = "Item Type Selector",
        default='OP1',
        items = [('OP1', "Accessory", ""),
                 ('OP2', "Bundle (Characters)", ""),
                 ('OP3', "Bundle (Shoes)", ""),
                 ('OP4', "Layered Cloth", ""),
                 ('OP5', "Store Model", "")
                ]
        )     # type: ignore
    
    ### Import Character ###
    rbx_item_field_entry: bpy.props.StringProperty(
        name="Item Field Entry",
        description="Username, URL or Item ID entered in the field",
        default="ID or URL",
        maxlen=100,
    ) # type: ignore

    rbx_bndl_char_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    def update_mesh_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies.
        If Meshes are disabled, Textures should be disabled (and unchecked).
        If Meshes AND Cages are disabled, Vertex Colors should be disabled (and unchecked).
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_bndl_char_choice_add_meshes:
            self.rbx_bndl_char_choice_add_textures = False
            
        # If both Meshes and Cages are unchecked, uncheck Vertex Colors
        if not self.rbx_bndl_char_choice_add_meshes and not self.rbx_bndl_char_choice_add_cages:
            self.rbx_bndl_char_choice_add_ver_col = False

    rbx_bndl_char_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_mesh_dependencies
    ) # type: ignore

    rbx_bndl_char_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = False
    ) # type: ignore

    rbx_bndl_char_choice_add_cages : bpy.props.BoolProperty(
    name="Cages",
    description="Cages property",
    default = False,
    update = update_mesh_dependencies
    ) # type: ignore

    rbx_bndl_char_choice_add_attachment : bpy.props.BoolProperty(
    name="Body Attachments",
    description="Body Attachments property",
    default = False
    ) # type: ignore

    rbx_bndl_char_choice_add_motor6d_attachment : bpy.props.BoolProperty(
    name="Motor6D Attachments",
    description="Motor6D Attachments property",
    default = False
    ) # type: ignore

    rbx_bndl_char_choice_add_bones : bpy.props.BoolProperty(
    name="Armature",
    description="Armature property",
    default = False
    ) # type: ignore

    rbx_bndl_char_choice_armature_at_origin : bpy.props.BoolProperty(
    name="Armature at Origin",
    description="Spawn Armature at Origin property",
    default = True
    ) # type: ignore

    rbx_bndl_char_choice_armature_link_meshes : bpy.props.BoolProperty(
    name="Link Armature to Meshes",
    description="Apply skin weights to existing body part meshes when importing armature",
    default = True
    ) # type: ignore

    rbx_bndl_char_choice_add_ver_col : bpy.props.BoolProperty(
    name="Vertex Colors",
    description="Vertex Colors property",
    default = False
    ) # type: ignore

    rbx_bndl_char_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore

    ### Dynamic Heads Properties ###
    def update_dyn_head_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies for Dynamic Heads.
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_dyn_heads_choice_add_meshes:
            self.rbx_dyn_heads_choice_add_textures = False
            
        # If both Meshes and Cages are unchecked, uncheck Vertex Colors
        if not self.rbx_dyn_heads_choice_add_meshes and not self.rbx_dyn_heads_choice_add_cages:
            self.rbx_dyn_heads_choice_add_ver_col = False

    rbx_dyn_heads_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    rbx_dyn_heads_choice_fix_location : bpy.props.BoolProperty(
    name="Spawn Positioned",
    description="Spawn the item where it sits on the body in game (head on the neck, hair on the head, clothes on the torso), using its attachment. It then follows the Body Parts Spawn at Origin option. Off: keep the position stored in the item's file. Shown only when the discovered item has a body",
    default = True
    ) # type: ignore

    rbx_dyn_heads_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_dyn_head_dependencies
    ) # type: ignore

    rbx_dyn_heads_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = False
    ) # type: ignore

    rbx_dyn_heads_choice_add_cages : bpy.props.BoolProperty(
    name="Cages",
    description="Cages property",
    default = False,
    update = update_dyn_head_dependencies
    ) # type: ignore

    rbx_dyn_heads_choice_add_attachment : bpy.props.BoolProperty(
    name="Accessory Attachments",
    description="Accessory Attachments property",
    default = False
    ) # type: ignore

    rbx_dyn_heads_choice_add_motor6d_attachment : bpy.props.BoolProperty(
    name="Motor6D Attachments",
    description="Motor6D Attachments property",
    default = False
    ) # type: ignore

    rbx_dyn_heads_choice_add_ver_col : bpy.props.BoolProperty(
    name="Vertex Colors",
    description="Vertex Colors property",
    default = False
    ) # type: ignore

    rbx_dyn_heads_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore

    rbx_dyn_heads_choice_add_facs : bpy.props.BoolProperty(
    name="Import FACS Animation",
    description="Build an animation of the head's own FACS facial expressions on the imported armature, with each expression on its own frame",
    default = False
    ) # type: ignore

    ### Accessory Properties ###
    def update_accessory_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies for Accessories.
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_accessory_choice_add_meshes:
            self.rbx_accessory_choice_add_textures = False
            
        # If Meshes are unchecked, uncheck Vertex Colors (Accessories don't have cages usually)
        if not self.rbx_accessory_choice_add_meshes:
            self.rbx_accessory_choice_add_ver_col = False

    rbx_accessory_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    rbx_accessory_choice_fix_location : bpy.props.BoolProperty(
    name="Spawn Positioned",
    description="Spawn the item where it sits on the body in game (head on the neck, hair on the head, clothes on the torso), using its attachment. It then follows the Body Parts Spawn at Origin option. Off: keep the position stored in the item's file. Shown only when the discovered item has a body",
    default = True
    ) # type: ignore

    rbx_accessory_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_accessory_dependencies
    ) # type: ignore

    rbx_accessory_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = True
    ) # type: ignore

    rbx_accessory_choice_add_attachment : bpy.props.BoolProperty(
    name="Accessory Attachments",
    description="Accessory Attachments property",
    default = True
    ) # type: ignore

    rbx_accessory_choice_add_ver_col : bpy.props.BoolProperty(
    name="Vertex Colors",
    description="Vertex Colors property",
    default = False
    ) # type: ignore

    rbx_accessory_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore


    ### Layered Cloth Properties ###
    def update_lc_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies for Layered Cloth.
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_lc_choice_add_meshes:
            self.rbx_lc_choice_add_textures = False
            
        # If Meshes AND Cages are unchecked, uncheck Vertex Colors
    # If Meshes AND Cages are unchecked, uncheck Vertex Colors
        if not self.rbx_lc_choice_add_meshes and not self.rbx_lc_choice_add_cages:
            self.rbx_lc_choice_add_ver_col = False

    rbx_lc_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    rbx_lc_choice_fix_location : bpy.props.BoolProperty(
    name="Spawn Positioned",
    description="Spawn the item where it sits on the body in game (head on the neck, hair on the head, clothes on the torso), using its attachment. It then follows the Body Parts Spawn at Origin option. Off: keep the position stored in the item's file. Shown only when the discovered item has a body",
    default = True
    ) # type: ignore

    rbx_lc_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_lc_dependencies
    ) # type: ignore

    rbx_lc_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = True
    ) # type: ignore

    rbx_lc_choice_add_cages : bpy.props.BoolProperty(
    name="Cages",
    description="Cages property",
    default = True,
    update = update_lc_dependencies
    ) # type: ignore

    rbx_lc_choice_add_attachment : bpy.props.BoolProperty(
    name="Attachments",
    description="Attachments property",
    default = True
    ) # type: ignore


    rbx_lc_choice_add_ver_col : bpy.props.BoolProperty(
    name="Vertex Colors",
    description="Vertex Colors property",
    default = False
    ) # type: ignore

    rbx_lc_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore


    ### Face Parts Properties ###
    def update_fp_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies for Face Parts.
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_fp_choice_add_meshes:
            self.rbx_fp_choice_add_textures = False
            
        # If Meshes AND Cages are unchecked, uncheck Vertex Colors
        if not self.rbx_fp_choice_add_meshes and not self.rbx_fp_choice_add_cages:
            self.rbx_fp_choice_add_ver_col = False

    rbx_fp_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    rbx_fp_choice_fix_location : bpy.props.BoolProperty(
    name="Spawn Positioned",
    description="Spawn the item where it sits on the body in game (head on the neck, hair on the head, clothes on the torso), using its attachment. It then follows the Body Parts Spawn at Origin option. Off: keep the position stored in the item's file. Shown only when the discovered item has a body",
    default = True
    ) # type: ignore

    rbx_fp_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_fp_dependencies
    ) # type: ignore

    rbx_fp_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = True
    ) # type: ignore

    rbx_fp_choice_add_cages : bpy.props.BoolProperty(
    name="Cages",
    description="Cages property",
    default = True,
    update = update_fp_dependencies
    ) # type: ignore

    rbx_fp_choice_add_attachment : bpy.props.BoolProperty(
    name="Attachments",
    description="Attachments property",
    default = True
    ) # type: ignore

    rbx_fp_choice_add_ver_col : bpy.props.BoolProperty(
    name="Vertex Colors",
    description="Vertex Colors property",
    default = False
    ) # type: ignore

    rbx_fp_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore












    ### Gears Properties ###
    def update_gears_dependencies(self, context):
        """
        Update callback to enforce checkbox dependencies for Gears.
        """
        # If Meshes are unchecked, uncheck Textures
        if not self.rbx_gears_choice_add_meshes:
            self.rbx_gears_choice_add_textures = False

    rbx_gears_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Spawn at Origin property",
    default = True
    ) # type: ignore

    rbx_gears_choice_fix_location : bpy.props.BoolProperty(
    name="Spawn Positioned",
    description="Spawn the gear in the right hand, where Roblox holds it in game. It then follows the Body Parts Spawn at Origin option. Off: keep the position stored in the gear's file. Shown only when the discovered item has a body",
    default = True
    ) # type: ignore

    rbx_gears_choice_add_meshes : bpy.props.BoolProperty(
    name="Meshes",
    description="Meshes property",
    default = True,
    update = update_gears_dependencies
    ) # type: ignore

    rbx_gears_choice_add_textures : bpy.props.BoolProperty(
    name="Textures",
    description="Textures property",
    default = True
    ) # type: ignore

    rbx_gears_choice_clean_tmp_meshes : bpy.props.BoolProperty(
    name="Cleanup tmp files (rbxm)",
    description="Cleanup tmp files property",
    default = False
    ) # type: ignore


    ### Model Import Properties ###
    rbx_model_choice_at_origin : bpy.props.BoolProperty(
    name="Spawn at Origin",
    description="Move imported model to world origin (preserving part offsets)",
    default = True
    ) # type: ignore

    rbx_model_choice_add_textures : bpy.props.BoolProperty(
    name="Import Textures / Colors",
    description="Apply part colors and material properties (roughness, metallic) to imported parts",
    default = True
    ) # type: ignore




    ### Import Character ###
    rbx_username_entered: bpy.props.StringProperty(
        name="Username Entered",
        description="Username of the character entered in the field",
        default="papa_boss332",
        maxlen=100,
    ) # type: ignore

    rbx_split : bpy.props.BoolProperty(
    name="Split accessories",
    description="Split accessories property",
    default = False
    ) # type: ignore

    ### Import Accessory ###
    rbx_accessory_entered: bpy.props.StringProperty(
        name="Accessory Entered",
        description="Accessory entered in the field",
        default="11996887739",
        maxlen=100,
    ) # type: ignore

    rbx_incl_cages : bpy.props.BoolProperty(
    name="Include Cages",
    description="Include Cages property",
    default = False
    ) # type: ignore 






    ##### BOUNDS #####
    ## UGC Boundaries: Hide Dummy ##
    rbx_bnds_hide : bpy.props.BoolProperty(
    name="Hide Dummy",
    description="Hide Dummy property",
    default = True
    )  # type: ignore
    
    ### UGC Boundaries ###    
    rbx_bnds_enum : bpy.props.EnumProperty(
        name = "Boundaries",
        description = "Boundaries spawn",
        default='OP1',
        items = [('OP1', "Hat", ""),
                 ('OP2', "Hair", ""),
                 ('OP3', "Face Center", ""),
                 ('OP4', "Face Front", ""),
                 ('OP5', "Neck", ""),
                 ('OP6', "Front", ""),
                 ('OP7', "Back", ""),
                 ('OP8', "Shoulder Right", ""),
                 ('OP9', "Shoulder Left", ""),
                 ('OP10', "Shoulder Neck", ""),
                 ('OP11', "Waist Back", ""),
                 ('OP12', "Waist Front", ""),
                 ('OP13', "Waist Center", "")
                ]
        )  # type: ignore
        
    ### Avatars Boundaries ###    
    rbx_bnds_avatar_enum : bpy.props.EnumProperty(
        name = "Avatars Boundaries",
        description = "Boundaries spawn",
        default='OP1',
        items = [('OP1', "Classic Avatars", ""),
                 ('OP2', "Rthro Avatars", ""),
                 ('OP3', "Slender Avatars", ""),
                 ('OP4', "Minimum Sizes", "")
                ]
        )     # type: ignore

    ### LC Boundaries ###    
    rbx_bnds_lc_enum : bpy.props.EnumProperty(
        name = "LC Boundaries",
        description = "Boundaries spawn",
        default='OP1',
        items = [('OP1', "LC Max Sizes", "")
                ]
        )  # type: ignore





    ##### DUMMIES #####
    rbx_dum_enum : bpy.props.EnumProperty(
        name = "Dummies",
        description = "Dummies",
        default='OP1',
        items = [('OP1', "R15: Blocky", ""),
                 ('OP2', "R15: Boy", ""),
                 ('OP3', "R15: Girl", ""),
                 ('OP4', "R15: Woman", ""),
                 ('OP5', "4.0: Lin", ""),
                 ('OP6', "4.0: Oakley", ""),
                 ('OP7', "3.0: Man", ""),
                 ('OP8', "3.0: Woman", ""),
                 ('OP9', "2.0: Robloxian 2.0", ""),
                 ('OP10', "Neoclassic: Skyler", ""),
                 ('OP11', "R6: Blocky", ""),
                 ('OP12', "Anime", "")
                ]
        )  # type: ignore

    ### WEAR R6 RIG ###
    ## Import Face ##
    rbx_face: bpy.props.StringProperty( 
        name="Accessory Face",
        description="Accessory Face ID to import",
        default="7987180607",
        maxlen=100,
    ) # type: ignore
    
    ## Import Shirt ##
    rbx_shirt: bpy.props.StringProperty(
        name="Accessory Shirt",
        description="Accessory Shirt ID to import",
        default="4047884046",
        maxlen=100,
    ) # type: ignore

    ## Import Pants ##
    rbx_pants: bpy.props.StringProperty(
        name="Accessory Pants",
        description="Accessory Pants ID to import",
        default="398635338",
        maxlen=100,
    )  # type: ignore





    ##### HAIRS #####
    ### Dummies Heads ###    
    rbx_dum_hd_enum : bpy.props.EnumProperty(
        name = "Dummies Heads",
        description = "Dummies Heads",
        default='OP1',
        items = [('OP1', "Classic Head", ""),
                 ('OP2', "Woman Head", ""),
                 ('OP3', "Woman Head v2", ""),
                 ('OP4', "Man Head", ""),
                 ('OP5', "R6 Head", "")
                ]
        )   # type: ignore
    




    ##### LC #####
    ### Layered Cloth Dummies ###    
    rbx_lc_dum_enum : bpy.props.EnumProperty(
        name = "LC Dummies",
        description = "Layered Cloth Dummies",
        default='OP1',
        items = [('OP1', "Default Mannequin", ""),
                 ('OP2', "Default Mannequin (separated)", ""),
                 ('OP3', "Roblox Boy", ""),
                 ('OP4', "Roblox Girl", ""),
                 ('OP5', "Roblox Man", ""),
                 ('OP6', "Roblox Woman", ""),
                 ('OP7', "Classic Male", ""),
                 ('OP8', "Classic Female", ""),
                 ('OP9', "Roblox Blocky", ""),
                 ('OP10', "Roblox Korblox", ""),
                 ('OP11', "Roblox Deathwalker", "")
                ]
        ) # type: ignore
        
    ### Layered Cloth Samples ###    
    rbx_lc_spl_enum : bpy.props.EnumProperty(
        name = "LC Samples",
        description = "Layered Cloth Samples",
        default='OP1',
        items = [('OP1', "Hair: Female Hair", ""),
                 ('OP2', "Jacket: Hoodie", ""),
                 ('OP3', "Pants: Cargo Pants", ""),
                 ('OP4', "Shoe: Skate", ""),
                 ('OP5', "Skirt: Tennis", "")
                ]
        ) # type: ignore
        
    ### Layered Cloth Animation Dummies ###    
    rbx_lc_dum_anim_enum : bpy.props.EnumProperty(
        name = "LC Animation Dummies",
        description = "Layered Cloth Dummies",
        default='OP1',
        items = [('OP1', "Roblox Woman", ""),
                 ('OP2', "Roblox Blocky", "")
                ]
        ) # type: ignore
    ### Layered Cloth Animations ###    
    rbx_lc_anim_enum : bpy.props.EnumProperty(
        name = "LC Animations",
        description = "Layered Cloth Animations",
        default='OP1',
        items = [('OP1', "No Animation", ""),
                 ('OP2', "Chapa-Giratoria", ""),
                 ('OP3', "Hokey Pokey", ""),
                 ('OP4', "Rumba Dancing", "")
                ]
        ) # type: ignore                     

    ### LC Animation V2 - Rig Selector ###
    ### To add more rigs, add a new entry below and update RIG_MAP in func_lc_animations.py
    rbx_lc_anim_v2_rig_enum : bpy.props.EnumProperty(
        name = "LC Anim Rig",
        description = "Select Rig for LC Animation",
        default='OP1',
        items = [
                 ('OP1', "R15 Blocky Rig", ""),        # Rig 1
                 ('OP2', "R15 Woman Rig", ""),          # Rig 2
                 #('OP3', "Plushie Template", ""),      # Rig 3 (add when ready)
                 #('OP4', "Multirig", ""),              # Rig 4 (add when ready)
                 #('OP5', "Multirig Faceless", ""),     # Rig 5 (add when ready)
                 ('OP6', "Default Mannequin (Skinned)", "Skinned mannequin: Roblox animations and a live body fit through its cage"),
                ]
        ) # type: ignore

    ### LC Animation V2 - Animation Type ###
    ### Bone direction (_B_ variant) is auto-detected at runtime
    rbx_lc_anim_v2_type_enum : bpy.props.EnumProperty(
        name = "LC Animation Type",
        description = "Select Animation Type",
        default='OP1',
        items = [
                 ('OP1', "Walk", ""),
                 ('OP2', "Run", ""),
                 ('OP3', "Move", ""),
                 ('OP4', "Idle", ""),
                ]
        ) # type: ignore





    ##### AVATARS #####   
    rbx_ava_enum : bpy.props.EnumProperty(
        name = "Avatars",
        description = "Avatars",
        default='OP1',
        items = [('OP1', "Blocky", ""),
                 ('OP2', "Round Male", ""),
                 ('OP3', "Anime", "")
                ]
        ) # type: ignore
    



    ##### ARMATURES #####    
    rbx_arma_enum : bpy.props.EnumProperty(
        name = "Armatures",
        description = "Armatures",
        default='OP1',
        items = [('OP1', "R15: Blocky Armature", ""),
                 ('OP2', "R15: Boy Armature", ""),
                 ('OP3', "R15: Girl Armature", ""),
                 ('OP4', "R15: Woman Armature", ""),
                 ('OP5', "Rthro: Boy Armature", ""),
                 ('OP6', "Rthro: Girl Armature", ""),
                 ('OP7', "Rthro: Normal Armature", ""),
                ]
        ) # type: ignore


    ### Upload Options ###
    rbx_upload_as_new: bpy.props.BoolProperty(
        name="Upload as New",
        description="Always create a new asset instead of updating the existing one (ignores stored Package ID)",
        default=False,
    ) # type: ignore

    rbx_upload_anim_as_new: bpy.props.BoolProperty(
        name="Upload as New",
        description="Always create a new asset instead of updating the existing one (ignores stored Animation ID)",
        default=True,
    ) # type: ignore


    ### Upload Mode ###
    rbx_upload_mode: bpy.props.EnumProperty(
        name="Upload Mode",
        description="Select what to upload",
        default='MESH',
        items=[
            ('MESH', "Upload Meshes", "Upload selected mesh objects to Roblox"),
            ('ANIMATION', "Upload Animation", "Upload animation from selected armature to Roblox"),
        ]
    ) # type: ignore


    ### Upload Animation Fields ###
    rbx_upload_anim_name: bpy.props.StringProperty(
        name="Animation Name",
        description="Name for the uploaded animation (leave empty to use action name)",
        default="",
        maxlen=100,
    ) # type: ignore

    rbx_upload_anim_desc: bpy.props.StringProperty(
        name="Description",
        description="Description for the uploaded animation (optional)",
        default="",
        maxlen=250,
    ) # type: ignore


    ### Advanced Upload (KeyframeSequence via Studio) ###
    rbx_adv_upload: bpy.props.BoolProperty(
        name="Advanced Upload",
        description="Transfer the animation to Roblox exactly as made in Blender, "
                    "keeping bone movement that the standard upload strips off",
        default=False,
    ) # type: ignore

    rbx_adv_anim_name: bpy.props.StringProperty(
        name="Animation Name",
        description="Name for the generated KeyframeSequence (leave empty to use the action name)",
        default="",
        maxlen=100,
    ) # type: ignore


    ### Import Beta (Discovery) ###
    rbx_import_beta_active : bpy.props.BoolProperty(
    name="Import Beta Active",
    description="Import Beta Active property",
    default = False
    ) # type: ignore

    ### Import My Avatar ###
    rbx_avatar_separate_by_material : bpy.props.BoolProperty(
    name="Separate by Material",
    description="Separate the imported avatar into one object per material",
    default = False
    ) # type: ignore

    # Cache for dynamic EnumProperty items to prevent Blender GC from
    # collecting the Python strings between draw calls (causes flickering).
    _enum_items_cache = {}

    def get_items_callback(self, context, category):
        items = []

        # Only Animations still use a dropdown. Every other discovery category
        # is a tick list (rbx_discovery_items), see rbx_import_discovery.rebuild_checklists().
        if category in glob_vars.discovered_items_data:
            for item in glob_vars.discovered_items_data[category]:
                # Identifier (Asset ID), Name (Asset Name), Description
                items.append((str(item['id']), item['name'], f"Asset ID: {item['id']}"))
        
        # Add "All Items" if there are multiple items (but NOT for Animations)
        if len(items) > 1 and category != "Animations":
            items.append(('ALL', "All Items", "Process all items in this category"))
            
        if not items:
            items.append(('NONE', "None", "No items found"))

        # Cache the items list on the class so Python keeps a reference alive.
        # Without this, Blender's GC can free the temporary strings between
        # UI draw calls, causing enum labels to flicker/disappear.
        PROPERTIES_RBX._enum_items_cache[category] = items
        return items

    # Body Parts, Dynamic Head, Accessory, Layered Cloth, Face Parts, Classics,
    # Gear, Models and Armature use tick lists (rbx_discovery_items), not dropdowns.


    ### Animations Properties ###

    rbx_enum_animations : bpy.props.EnumProperty(
        name = "Animations",
        description = "Discovered Animations",
        items = lambda self, context: PROPERTIES_RBX.get_items_callback(self, context, "Animations")
    ) # type: ignore

    def poll_armature(self, obj):
        """Filter for armature objects only."""
        return obj.type == 'ARMATURE'

    rbx_anim_armature_target : bpy.props.PointerProperty(
        name = "Target Armature",
        description = "Select armature to apply animation to",
        type = bpy.types.Object,
        poll = poll_armature
    ) # type: ignore


    ### Attach & Parent (Dummy tab) ###

    def _attach_target_update(self, context):
        """Drop a bone name that no longer belongs to the picked target."""
        target = self.rbx_attach_target
        if target is None or target.type != 'ARMATURE':
            if self.rbx_attach_bone:
                self.rbx_attach_bone = ""
        elif self.rbx_attach_bone and self.rbx_attach_bone not in target.data.bones:
            self.rbx_attach_bone = ""

    rbx_attach_target : bpy.props.PointerProperty(
        name = "Attach To",
        description = "Object to attach the selected item to "
                      "(an attachment, a mesh, or an armature)",
        type = bpy.types.Object,
        update = _attach_target_update
    ) # type: ignore

    rbx_attach_bone : bpy.props.StringProperty(
        name = "Bone",
        description = "Bone of the target armature to attach the item to",
        default = ""
    ) # type: ignore

    rbx_attach_bone_mode : bpy.props.EnumProperty(
        name = "Parent As",
        description = "How the item should follow the bone",
        default = 'OBJECT',
        items = [
            ('OBJECT', "Object",
             "Bone-parent the item. It follows the bone rigidly and the mesh is not deformed"),
            ('WEIGHTS', "Weights",
             "Add an Armature modifier and a full-weight vertex group for the bone, "
             "so the mesh deforms with it"),
        ]
    ) # type: ignore

    def get_anim_sub_callback(self, context):
        """Dynamically list sub-animations (KeyframeSequences) from glob_vars."""
        items = []
        anim_subs = getattr(glob_vars, 'rbx_anim_sub_items', [])
        for idx, sub in enumerate(anim_subs):
            identifier = str(idx)
            name = sub.get('name', f"Animation {idx}")
            desc = f"Sub-animation: {name}"
            items.append((identifier, name, desc))
        if not items:
            items.append(('NONE', "No Sub-Animations", "Download animation first"))
        PROPERTIES_RBX._enum_items_cache["anim_sub"] = items
        return items

    rbx_anim_sub_enum : bpy.props.EnumProperty(
        name = "Sub-Animation",
        description = "Select which animation to import from the file",
        items = get_anim_sub_callback
    ) # type: ignore

    ##### OTHER FUNCTIONS ##### 
    ### NORMALS ###    
    rbx_face_enum : bpy.props.EnumProperty(
        name = "Faces",
        description = "Recalculate Faces",
        default='OP1',
        items = [('OP1', "Selected Only", ""),
                 ('OP2', "All Faces", "")
                ]
        ) # type: ignore
    
        ## Other Functions: Origin to Geometry ##
    rbx_of_orig : bpy.props.BoolProperty(
    name="Origin to Geometry",
    description="Origin to Geometry property",
    default = True
    ) # type: ignore
    
    ## Other Functions: Apply all Transforms ##
    rbx_of_trsf : bpy.props.BoolProperty(
    name="Apply all Transforms",
    description="Apply all Transforms property",
    default = True
    )  # type: ignore





    ####   Check for update addon  ####
    '''rbx_url = 'https://github.com/Gl2imm/RBX_Toolbox/releases.atom'
    try:
        full_text = requests.get(rbx_url, allow_redirects=True).text
    except:
        pass
    else:
        split_1 = full_text.split('536450223/')[1]
        glob_vars.lts_ver = split_1.split('</id>')[0]'''

    if has_internet_connection():
        rbx_result = get_latest_release("Gl2imm/RBX_Toolbox", prefer="RBX_Toolbox")
        if rbx_result is not None:
            rbx_latest_title, rbx_latest_tag, rbx_zip_url = rbx_result
            glob_vars.lts_title = rbx_latest_title
            glob_vars.lts_zip_url = rbx_zip_url
            if glob_vars.update_test == True:
                glob_vars.lts_ver = "v.999.0"
            else:
                glob_vars.lts_ver = rbx_latest_tag
    else:
        print("No internet connection. Skipping RBX Toolbox update check.")




    ####   Check for update AEPBR  ####
    if has_internet_connection():
        result = get_latest_release("paribeshere/AEPBR")
        if result is not None:
            latest_title, latest_tag, aepbr_zip_url = result
            latest_tag = latest_tag.split("v.")[1]
            glob_vars.aepbr_lts_ver = latest_tag
            glob_vars.aepbr_lts_title = latest_title
            glob_vars.aepbr_lts_zip_url = aepbr_zip_url
    else:
        print("No internet connection. Skipping AEPBR update check.")




    ## not in use just show disabled bones in LC dummies##
    rbx_bn_disabled : bpy.props.BoolProperty(
    name="Bones",
    description="Shows Disabled Bones",
    default = False
    ) # type: ignore
        
    ## not in use just for display in test mode ##
    recolor_folder: bpy.props.StringProperty(name="Folder",
                                        description="Select Recolor textures folder",
                                        default="",
                                        maxlen=1024,
                                        subtype="DIR_PATH") # type: ignore
    