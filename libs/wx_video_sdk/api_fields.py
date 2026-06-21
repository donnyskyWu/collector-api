class WxVApiFields:
    class Auth:
        prefix = "/auth"
        auth_login_code = prefix + "/auth_login_code"
        auth_data = prefix + "/auth_data"
        auth_login_status = prefix + "/auth_login_status"

    class Helper:
        prefix = "/helper"
        helper_upload_params = prefix + "/helper_upload_params"
        helper_merlin_mmdata = prefix + "/hepler_merlin_mmdata"

    class Comment:
        prefix = "/comment"
        comment_list = prefix + "/comment_list"
        create_comment = prefix + "/create_comment"

    class Post:
        prefix = "/post"
        post_list = prefix + "/post_list"
        post_update_visible = prefix + "/post_update_visible"
        new_post_total_data = "/statistic/new_post_total_data"

    class PrivateMsg:
        prefix = "/private-msg"
        get_login_cookie = prefix + "/get-login-cookie"
        get_new_msg = prefix + "/get-new-msg"
        get_history_msg = prefix + "/get-history-msg"
        send_private_msg = prefix + "/send-private-msg"
        upload_media_info = prefix + "/upload-media-info"

    class Live:
        prefix = "/live"
        get_live_replay_list_v2 = prefix + "/get_live_replay_list_v2"
        get_live_permission_apply_status = prefix + "/get_live_permission_apply_status"

    class LiveStatistic:
        prefix = "/statistic"
        live_total_data = prefix + "/live_total_data"
        fans_trend = prefix + "/fans_trend"
        fans_portrait = prefix + "/fans_portrait"
        new_post_total_data = prefix + "/new_post_total_data"
        get_finder_total_statics = prefix + "/get-finder-total-statics"


    class LiveHistory:
        prefix = "/live"
        get_live_history = prefix + "/get_live_history"


class VideoVisibleTypes:
    Public = 1
    Private = 3
